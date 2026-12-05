from __future__ import annotations

import json
import os
import re
import threading
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

from .hardware import AUTO, MODEL_CHOICES
from .hotkeys import (
    DEFAULT_HOLD_HOTKEY,
    DEFAULT_TOGGLE_HOTKEY,
    parse_hold_hotkey,
    parse_hotkey,
    shortcut_conflict,
)

MAX_VOCABULARY_TERMS = 200
MAX_VOCABULARY_TERM_LENGTH = 60
MAX_MEMORY_FOLDERS = 20
# Typing calibration keeps the latest few tests so one rushed or distracted
# attempt does not decide the time-saved figure on its own.
MAX_TYPING_SAMPLES = 5
TYPING_WPM_RANGE = (5.0, 250.0)


def default_settings_path() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "Wordwright" / "settings.json"
    return Path.home() / ".wordwright" / "settings.json"


def parse_vocabulary(text: str) -> tuple[str, ...]:
    """Split user-entered vocabulary on new lines or commas, de-duplicated."""

    terms: list[str] = []
    seen: set[str] = set()
    for raw in re.split(r"[\n,]", text):
        term = " ".join(raw.split())
        if term and term.casefold() not in seen:
            seen.add(term.casefold())
            terms.append(term)
    return tuple(terms)


def normalize_folder(path: str | Path) -> str:
    return os.path.normpath(str(path))


def same_folder(first: str, second: str) -> bool:
    return os.path.normcase(normalize_folder(first)) == os.path.normcase(
        normalize_folder(second)
    )


def memory_folder_labels(folders: tuple[str, ...]) -> dict[str, str]:
    """Return compact, unambiguous folder names for the UI and tray."""

    names = {folder: Path(folder).name or folder for folder in folders}
    counts: dict[str, int] = {}
    for name in names.values():
        counts[name.casefold()] = counts.get(name.casefold(), 0) + 1
    return {
        folder: name if counts[name.casefold()] == 1 else f"{name} ({Path(folder).parent})"
        for folder, name in names.items()
    }


@dataclass(frozen=True, slots=True)
class UserSettings:
    """User-controlled preferences that are safe to persist locally."""

    show_overlay_always: bool = True
    overlay_position: str = "top_center"
    sounds_enabled: bool = False
    start_sound_path: str | None = None
    stop_sound_path: str | None = None
    hotkey: str = DEFAULT_TOGGLE_HOTKEY
    hold_hotkey: str = DEFAULT_HOLD_HOTKEY
    model_choice: str = AUTO
    vocabulary: tuple[str, ...] = ()
    microphone_device: str | None = None
    # Memory is off when no active folder is selected. Remembered folders let
    # the user switch destinations without browsing for the same folder again.
    memory_folders: tuple[str, ...] = ()
    memory_folder: str | None = None
    memory_archive_days: int | None = None
    # Words per minute from the user's own typing calibrations, newest last.
    typing_wpm_samples: tuple[float, ...] = ()

    @property
    def typing_wpm(self) -> float | None:
        """Average calibrated typing speed, or None before calibration."""

        if not self.typing_wpm_samples:
            return None
        return sum(self.typing_wpm_samples) / len(self.typing_wpm_samples)


class SettingsStore:
    """Thread-safe JSON settings store with privacy-safe defaults."""

    _POSITIONS = {"top_center", "bottom_center", "left_center", "right_center"}

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or default_settings_path()
        self._lock = threading.RLock()
        self._settings = self._load()

    @property
    def path(self) -> Path:
        return self._path

    def snapshot(self) -> UserSettings:
        with self._lock:
            return replace(self._settings)

    def update(self, **changes: Any) -> UserSettings:
        for key in ("vocabulary", "memory_folders", "typing_wpm_samples"):
            if key in changes:
                changes[key] = tuple(changes[key])
        with self._lock:
            candidate = replace(self._settings, **changes)
            self._validate(candidate)
            self._settings = candidate
            self._save(candidate)
            return replace(candidate)

    def add_memory_folder(self, folder: str | Path, activate: bool = True) -> UserSettings:
        folder = normalize_folder(folder)
        with self._lock:
            current = self._settings
            existing = next(
                (item for item in current.memory_folders if same_folder(item, folder)),
                None,
            )
            folders = current.memory_folders if existing else (*current.memory_folders, folder)
            selected = existing or folder
            return self.update(
                memory_folders=folders,
                memory_folder=selected if activate else current.memory_folder,
            )

    def add_typing_sample(self, words_per_minute: float) -> UserSettings:
        """Record one typing calibration, keeping only the latest few."""

        with self._lock:
            samples = (*self._settings.typing_wpm_samples, round(float(words_per_minute), 1))
            return self.update(typing_wpm_samples=samples[-MAX_TYPING_SAMPLES:])

    def clear_typing_samples(self) -> UserSettings:
        return self.update(typing_wpm_samples=())

    def remove_memory_folder(self, folder: str) -> UserSettings:
        """Forget a destination without deleting any transcript files."""

        with self._lock:
            current = self._settings
            folders = tuple(
                item for item in current.memory_folders if not same_folder(item, folder)
            )
            active = current.memory_folder
            if active is not None and same_folder(active, folder):
                active = None
            return self.update(memory_folders=folders, memory_folder=active)

    def set_memory_destination(self, folder: str | None) -> UserSettings:
        with self._lock:
            if folder is None:
                return self.update(memory_folder=None)
            match = next(
                (item for item in self._settings.memory_folders if same_folder(item, folder)),
                None,
            )
            if match is None:
                raise ValueError("Add a folder before saving transcriptions to it.")
            return self.update(memory_folder=match)

    @staticmethod
    def _migrate(raw: dict[str, Any]) -> dict[str, Any]:
        """Accept settings left by the short-lived history test builds."""

        migrated = dict(raw)
        old_folders = migrated.pop("history_folders", None)
        old_folder = migrated.pop("history_folder", None)
        old_enabled = migrated.pop("history_enabled", None)
        if "memory_folders" not in migrated:
            folders = list(old_folders) if isinstance(old_folders, list) else []
            if isinstance(old_folder, str) and old_folder and not any(
                same_folder(item, old_folder) for item in folders
            ):
                folders.append(old_folder)
            if folders:
                migrated["memory_folders"] = folders
        if "memory_folder" not in migrated and isinstance(old_folder, str) and old_folder:
            if old_enabled is not False:
                migrated["memory_folder"] = old_folder
        return migrated

    def _load(self) -> UserSettings:
        if not self._path.is_file():
            return UserSettings()
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            return UserSettings()
        if not isinstance(raw, dict):
            return UserSettings()
        raw = self._migrate(raw)
        known = {
            key: tuple(value)
            if key in {"vocabulary", "memory_folders", "typing_wpm_samples"}
            and isinstance(value, list)
            else value
            for key, value in raw.items()
            if key in UserSettings.__dataclass_fields__
        }
        # Settings written before hold-to-dictate had no second shortcut. If
        # the old toggle includes the new Ctrl+Alt hold chord, move only that
        # legacy default to the new non-overlapping toggle default.
        if "hold_hotkey" not in raw:
            known["hold_hotkey"] = DEFAULT_HOLD_HOTKEY
            try:
                toggle = parse_hotkey(known.get("hotkey", DEFAULT_TOGGLE_HOTKEY))
                hold = parse_hold_hotkey(DEFAULT_HOLD_HOTKEY)
                if shortcut_conflict(toggle, hold):
                    known["hotkey"] = DEFAULT_TOGGLE_HOTKEY
            except ValueError:
                pass
        try:
            settings = UserSettings(**known)
            self._validate(settings)
            return settings
        except (TypeError, ValueError):
            pass
        # Fall back to field by field so one bad value never wipes out the
        # rest of the user's preferences.
        settings = UserSettings()
        for key, value in sorted(known.items(), key=lambda item: item[0] == "memory_folder"):
            try:
                candidate = replace(settings, **{key: value})
                self._validate(candidate)
            except (TypeError, ValueError):
                continue
            settings = candidate
        return settings

    def _save(self, settings: UserSettings) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(asdict(settings), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, self._path)

    def _validate(self, settings: UserSettings) -> None:
        if settings.overlay_position not in self._POSITIONS:
            raise ValueError(f"Unsupported overlay position: {settings.overlay_position}")
        toggle = parse_hotkey(settings.hotkey)
        hold = parse_hold_hotkey(settings.hold_hotkey)
        conflict = shortcut_conflict(toggle, hold)
        if conflict:
            raise ValueError(conflict)
        if settings.model_choice not in MODEL_CHOICES:
            raise ValueError(f"Unsupported speech model: {settings.model_choice}")
        if settings.microphone_device is not None and (
            not isinstance(settings.microphone_device, str)
            or not settings.microphone_device.strip()
        ):
            raise ValueError("The microphone device must be a non-empty name or null.")
        if len(settings.vocabulary) > MAX_VOCABULARY_TERMS:
            raise ValueError(f"Vocabulary is limited to {MAX_VOCABULARY_TERMS} terms.")
        for term in settings.vocabulary:
            if not isinstance(term, str) or not term.strip():
                raise ValueError("Vocabulary terms must be non-empty text.")
            if len(term) > MAX_VOCABULARY_TERM_LENGTH:
                raise ValueError(
                    f"Vocabulary terms are limited to {MAX_VOCABULARY_TERM_LENGTH} characters."
                )
        if len(settings.memory_folders) > MAX_MEMORY_FOLDERS:
            raise ValueError(f"Wordwright can remember up to {MAX_MEMORY_FOLDERS} folders.")
        for folder in settings.memory_folders:
            if not isinstance(folder, str) or not folder.strip():
                raise ValueError("Memory folders must be non-empty folder paths.")
        if settings.memory_folder is not None and not any(
            same_folder(settings.memory_folder, folder)
            for folder in settings.memory_folders
        ):
            raise ValueError("Add a folder before saving transcriptions to it.")
        if settings.memory_archive_days is not None and (
            not isinstance(settings.memory_archive_days, int)
            or isinstance(settings.memory_archive_days, bool)
            or not 1 <= settings.memory_archive_days <= 3650
        ):
            raise ValueError("Auto Archive must be between 1 and 3650 days.")
        if len(settings.typing_wpm_samples) > MAX_TYPING_SAMPLES:
            raise ValueError(f"Keep at most {MAX_TYPING_SAMPLES} typing calibrations.")
        low, high = TYPING_WPM_RANGE
        for sample in settings.typing_wpm_samples:
            if (
                not isinstance(sample, (int, float))
                or isinstance(sample, bool)
                or not low <= sample <= high
            ):
                raise ValueError(
                    f"Typing speed must be between {low:.0f} and {high:.0f} words per minute."
                )
