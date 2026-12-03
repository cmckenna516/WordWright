"""Optional, local transcript memory stored as plain Markdown files.

Memory is deliberately file-first: every completed dictation becomes one
Markdown file in a folder selected by the user.  The files are the source of
truth and remain useful in Explorer, Obsidian, or any text editor without
Wordwright running.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, Iterable


@dataclass(frozen=True, slots=True)
class MemoryEntry:
    path: Path
    captured_at: datetime
    duration_seconds: float
    word_count: int
    text: str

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

    def add(self, entry: MemoryEntry) -> None:
        self.dictations += 1
        self.words += entry.word_count
        self.seconds += entry.duration_seconds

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
    """Write and read Wordwright Markdown notes in user-selected folders."""

    def __init__(self, now: Callable[[], datetime] | None = None) -> None:
        self._now = now or (lambda: datetime.now().astimezone())

    def save(self, folder: Path | str, text: str, audio_seconds: float) -> Path:
        folder = Path(folder)
        if not folder.is_dir():
            raise FileNotFoundError("The selected Memory folder is not available.")
        body = text.strip()
        if not body:
            raise ValueError("An empty transcription cannot be saved.")

        moment = self._now()
        if moment.tzinfo is None:
            moment = moment.astimezone()
        path = self._available_path(folder, moment.strftime("%Y-%m-%d %H-%M-%S"))
        word_count = len(body.split())
        duration = max(0.0, float(audio_seconds))
        contents = (
            "---\n"
            "wordwright: true\n"
            f"captured_at: {moment.isoformat(timespec='seconds')}\n"
            f"duration_seconds: {duration:.3f}\n"
            f"word_count: {word_count}\n"
            "---\n\n"
            f"{body}\n"
        )
        temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        try:
            temporary.write_text(contents, encoding="utf-8", newline="\n")
            os.replace(temporary, path)
        finally:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
        return path

    @staticmethod
    def _available_path(folder: Path, stem: str) -> Path:
        candidate = folder / f"{stem}.md"
        suffix = 2
        while candidate.exists():
            candidate = folder / f"{stem}-{suffix}.md"
            suffix += 1
        return candidate

    @staticmethod
    def read(path: Path | str) -> MemoryEntry | None:
        path = Path(path)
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
            captured_at = datetime.fromisoformat(metadata["captured_at"])
            duration = max(0.0, float(metadata["duration_seconds"]))
        except (KeyError, TypeError, ValueError):
            return None
        text = body.strip()
        try:
            recorded_words = max(0, int(metadata.get("word_count", "0")))
        except ValueError:
            recorded_words = 0
        # External edits are expected. Reflect them in the browser and stats.
        word_count = len(text.split()) if text else recorded_words
        return MemoryEntry(path, captured_at, duration, word_count, text)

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
                    entry = self.read(path)
                    if entry is not None:
                        entries.append(entry)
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
        """Move old root-level Wordwright notes into ``Archive``.

        This never deletes or compresses notes, and it deliberately leaves
        user-created subfolders alone.
        """

        folder = Path(folder)
        if not folder.is_dir() or days < 1:
            return 0
        cutoff = (today or date.today()) - timedelta(days=days)
        archive = folder / "Archive"
        moved = 0
        for path in list(folder.glob("*.md")):
            entry = self.read(path)
            if entry is None or entry.captured_at.astimezone().date() >= cutoff:
                continue
            archive.mkdir(exist_ok=True)
            destination = self._available_path(archive, path.stem)
            try:
                path.replace(destination)
            except OSError:
                continue
            moved += 1
        return moved
