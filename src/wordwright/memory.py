"""Private, efficient transcript memory stored as plain daily Markdown.

Wordwright appends each completed dictation immediately to one file per day.
The scanner reads only entry metadata until the user previews or searches the
text, so the feature stays quiet while dictation is running and lightweight as
the library grows. No database, background watcher, or network service is
used; the Markdown files remain the source of truth.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, Iterable


_ENTRY_PREFIX = b"<!-- wordwright-entry: "
_ENTRY_SUFFIX = b" -->"
_DAILY_FILE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})(?: Wordwright(?:-\d+)?)?\.md$"
)


@dataclass(frozen=True, slots=True)
class MemoryEntry:
    path: Path
    captured_at: datetime
    duration_seconds: float
    word_count: int
    body_start: int | None = None
    body_end: int | None = None
    inline_text: str | None = None
    # Seconds from releasing the shortcut to having text, recorded from
    # v0.6.0. Older entries read as 0, which slightly flatters time saved.
    processing_seconds: float = 0.0

    @property
    def words_per_minute(self) -> float:
        if self.duration_seconds <= 0:
            return 0.0
        return self.word_count * 60 / self.duration_seconds


@dataclass(slots=True)
class Totals:
    dictations: int = 0
    words: int = 0
    seconds: float = 0.0
    processing_seconds: float = 0.0

    def add(self, entry: MemoryEntry) -> None:
        self.dictations += 1
        self.words += entry.word_count
        self.seconds += entry.duration_seconds
        self.processing_seconds += entry.processing_seconds

    def seconds_saved(self, typing_wpm: float | None) -> float | None:
        """Typing time for the same words minus speaking and waiting time.

        Returns None until the user has calibrated a typing speed. The result
        can be negative: an honest number is the point.
        """

        if not typing_wpm or typing_wpm <= 0:
            return None
        typing_seconds = self.words * 60 / typing_wpm
        return typing_seconds - self.seconds - self.processing_seconds

    @property
    def words_per_minute(self) -> float:
        if self.seconds <= 0:
            return 0.0
        return self.words * 60 / self.seconds


@dataclass(slots=True)
class MemoryStats:
    today: Totals = field(default_factory=Totals)
    week: Totals = field(default_factory=Totals)
    all_time: Totals = field(default_factory=Totals)


class TranscriptMemory:
    """Append, browse, and summarize Wordwright's Markdown memory."""

    def __init__(self, now: Callable[[], datetime] | None = None) -> None:
        self._now = now or (lambda: datetime.now().astimezone())

    def save(
        self,
        folder: Path | str,
        text: str,
        audio_seconds: float,
        processing_seconds: float | None = None,
        model: str | None = None,
    ) -> Path:
        folder = Path(folder)
        if not folder.is_dir():
            raise FileNotFoundError("The selected Memory folder is not available.")
        body = text.strip()
        if not body:
            raise ValueError("An empty transcription cannot be saved.")

        moment = self._now()
        if moment.tzinfo is None:
            moment = moment.astimezone()
        path = self._daily_path(folder, moment.date())
        duration = max(0.0, float(audio_seconds))
        words = len(body.split())
        fields: dict[str, object] = {
            "captured_at": moment.isoformat(timespec="seconds"),
            "duration_seconds": round(duration, 3),
            "word_count": words,
        }
        if processing_seconds is not None:
            fields["processing_seconds"] = round(max(0.0, float(processing_seconds)), 3)
        if model:
            # Lets speed and accuracy be compared between speech engines.
            fields["model"] = str(model)
        metadata = json.dumps(
            fields,
            ensure_ascii=True,
            separators=(",", ":"),
        )
        block = (
            f"<!-- wordwright-entry: {metadata} -->\n"
            f"## {moment:%H:%M:%S} · {self._format_duration(duration)} · "
            f"{words} word{'' if words == 1 else 's'}\n\n"
            f"{body}\n\n"
        ).encode("utf-8")
        header = (
            f"# {moment:%A, %B} {moment.day}, {moment.year}\n\n".encode("utf-8")
            if not path.exists()
            else b""
        )
        # A single append per dictation keeps the hot path short and prevents
        # entries from interleaving. Wordwright's single-instance guard means
        # there is only one writer for its own files.
        with path.open("ab") as handle:
            handle.write(header + block)
        return path

    @staticmethod
    def _format_duration(seconds: float) -> str:
        total = max(0, int(round(seconds)))
        return f"{total // 60}:{total % 60:02d}"

    @staticmethod
    def _available_path(folder: Path, stem: str) -> Path:
        candidate = folder / f"{stem}.md"
        suffix = 2
        while candidate.exists():
            candidate = folder / f"{stem}-{suffix}.md"
            suffix += 1
        return candidate

    @staticmethod
    def _is_wordwright_daily(path: Path) -> bool:
        try:
            with path.open("rb") as handle:
                return _ENTRY_PREFIX in handle.read(2048)
        except OSError:
            return False

    def _daily_path(self, folder: Path, day: date) -> Path:
        """Avoid modifying an unrelated Obsidian daily note with the same date."""

        primary = folder / f"{day.isoformat()}.md"
        if not primary.exists() or self._is_wordwright_daily(primary):
            return primary
        stem = f"{day.isoformat()} Wordwright"
        suffix = 1
        while True:
            candidate = folder / f"{stem}{'' if suffix == 1 else f'-{suffix}'}.md"
            if not candidate.exists() or self._is_wordwright_daily(candidate):
                return candidate
            suffix += 1

    @staticmethod
    def _metadata(raw: bytes) -> tuple[datetime, float, int, float] | None:
        line = raw.strip()
        if not line.startswith(_ENTRY_PREFIX) or not line.endswith(_ENTRY_SUFFIX):
            return None
        try:
            payload = json.loads(line[len(_ENTRY_PREFIX) : -len(_ENTRY_SUFFIX)])
            captured = datetime.fromisoformat(str(payload["captured_at"]))
            duration = max(0.0, float(payload["duration_seconds"]))
            words = max(0, int(payload["word_count"]))
            processing = max(0.0, float(payload.get("processing_seconds", 0.0)))
        except (AttributeError, KeyError, TypeError, ValueError, json.JSONDecodeError):
            return None
        return captured, duration, words, processing

    def _daily_entries(self, path: Path) -> list[MemoryEntry]:
        result: list[MemoryEntry] = []
        current: tuple[datetime, float, int, float] | None = None
        body_start: int | None = None
        try:
            with path.open("rb") as handle:
                while True:
                    position = handle.tell()
                    line = handle.readline()
                    if not line:
                        if current is not None and body_start is not None:
                            result.append(
                                MemoryEntry(
                                    path,
                                    current[0],
                                    current[1],
                                    current[2],
                                    body_start,
                                    position,
                                    processing_seconds=current[3],
                                )
                            )
                        break
                    metadata = self._metadata(line)
                    if metadata is None:
                        continue
                    if current is not None and body_start is not None:
                        result.append(
                            MemoryEntry(
                                path,
                                current[0],
                                current[1],
                                current[2],
                                body_start,
                                position,
                                processing_seconds=current[3],
                            )
                        )
                    current = metadata
                    # Skip the readable heading and blank line before the body.
                    handle.readline()
                    handle.readline()
                    body_start = handle.tell()
        except OSError:
            return []
        return result

    @staticmethod
    def _legacy_entry(path: Path) -> MemoryEntry | None:
        """Read v0.5.0's one-file-per-transcription format."""

        try:
            raw = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        if not raw.startswith("---\n"):
            return None
        try:
            header, body = raw[4:].split("\n---\n", 1)
        except ValueError:
            return None
        metadata: dict[str, str] = {}
        for line in header.splitlines():
            key, separator, value = line.partition(":")
            if separator:
                metadata[key.strip()] = value.strip()
        if metadata.get("wordwright", "").casefold() != "true":
            return None
        try:
            captured = datetime.fromisoformat(metadata["captured_at"])
            duration = max(0.0, float(metadata["duration_seconds"]))
            recorded_words = max(0, int(metadata.get("word_count", "0")))
        except (KeyError, TypeError, ValueError):
            return None
        text = body.strip()
        return MemoryEntry(
            path,
            captured,
            duration,
            len(text.split()) if text else recorded_words,
            inline_text=text,
        )

    def text(self, entry: MemoryEntry) -> str:
        """Load a transcript body only when preview or search needs it."""

        if entry.inline_text is not None:
            return entry.inline_text
        if entry.body_start is None or entry.body_end is None:
            return ""
        try:
            with entry.path.open("rb") as handle:
                handle.seek(entry.body_start)
                raw = handle.read(max(0, entry.body_end - entry.body_start))
        except OSError:
            return ""
        return raw.decode("utf-8", errors="replace").strip()

    def entries(self, folders: Iterable[Path | str]) -> list[MemoryEntry]:
        entries: list[MemoryEntry] = []
        seen: set[Path] = set()
        for folder_value in folders:
            folder = Path(folder_value)
            if not folder.is_dir():
                continue
            try:
                paths = folder.rglob("*.md")
                for path in paths:
                    try:
                        resolved = path.resolve()
                    except OSError:
                        resolved = path
                    if resolved in seen:
                        continue
                    seen.add(resolved)
                    if self._is_wordwright_daily(path):
                        entries.extend(self._daily_entries(path))
                    else:
                        legacy = self._legacy_entry(path)
                        if legacy is not None:
                            entries.append(legacy)
            except OSError:
                continue
        entries.sort(key=lambda item: item.captured_at, reverse=True)
        return entries

    @staticmethod
    def stats(entries: Iterable[MemoryEntry], today: date | None = None) -> MemoryStats:
        today = today or date.today()
        week_start = today - timedelta(days=6)
        result = MemoryStats()
        for entry in entries:
            result.all_time.add(entry)
            day = entry.captured_at.astimezone().date()
            if week_start <= day <= today:
                result.week.add(entry)
            if day == today:
                result.today.add(entry)
        return result

    def archive_older_than(
        self,
        folder: Path | str,
        days: int,
        today: date | None = None,
    ) -> int:
        """Move old root-level Wordwright files into ``Archive``.

        Daily files move as a whole. Legacy v0.5.0 notes remain supported.
        Nothing is deleted or compressed, and user-created subfolders are left
        alone.
        """

        folder = Path(folder)
        if not folder.is_dir() or days < 1:
            return 0
        cutoff = (today or date.today()) - timedelta(days=days)
        archive = folder / "Archive"
        moved = 0
        for path in list(folder.glob("*.md")):
            match = _DAILY_FILE.match(path.name)
            file_day: date | None = None
            if match:
                try:
                    if self._is_wordwright_daily(path):
                        file_day = date(*(int(part) for part in match.groups()))
                except ValueError:
                    file_day = None
            else:
                legacy = self._legacy_entry(path)
                if legacy is not None:
                    file_day = legacy.captured_at.astimezone().date()
            if file_day is None or file_day >= cutoff:
                continue
            archive.mkdir(exist_ok=True)
            destination = self._available_path(archive, path.stem)
            try:
                path.replace(destination)
            except OSError:
                continue
            moved += 1
        return moved
