from __future__ import annotations

import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

from wordwright.memory import TranscriptMemory


class TranscriptMemoryTests(unittest.TestCase):
    def test_saves_one_plain_markdown_file_per_transcription(self) -> None:
        moment = datetime(2026, 12, 3, 14, 25, 30, tzinfo=timezone.utc)
        memory = TranscriptMemory(now=lambda: moment)
        with tempfile.TemporaryDirectory() as directory:
            path = memory.save(directory, "Testing one, two, three.", 12.5)
            contents = path.read_text(encoding="utf-8")

        self.assertEqual(path.name, "2026-12-03 14-25-30.md")
        self.assertIn("wordwright: true", contents)
        self.assertIn("duration_seconds: 12.500", contents)
        self.assertIn("word_count: 4", contents)
        self.assertTrue(contents.endswith("Testing one, two, three.\n"))

    def test_same_second_uses_a_collision_safe_name(self) -> None:
        moment = datetime(2026, 12, 3, 14, 25, 30, tzinfo=timezone.utc)
        memory = TranscriptMemory(now=lambda: moment)
        with tempfile.TemporaryDirectory() as directory:
            first = memory.save(directory, "First", 1)
            second = memory.save(directory, "Second", 1)

        self.assertEqual(first.name, "2026-12-03 14-25-30.md")
        self.assertEqual(second.name, "2026-12-03 14-25-30-2.md")

    def test_requires_an_existing_selected_folder(self) -> None:
        memory = TranscriptMemory()
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "missing"
            with self.assertRaises(FileNotFoundError):
                memory.save(missing, "Do not lose this", 3)

    def test_reader_ignores_unrelated_markdown(self) -> None:
        memory = TranscriptMemory()
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "ordinary.md").write_text("# Not a dictation\n", encoding="utf-8")

            self.assertEqual(memory.entries([folder]), [])

    def test_external_text_edits_are_reflected(self) -> None:
        moment = datetime(2026, 12, 3, 14, 25, 30, tzinfo=timezone.utc)
        memory = TranscriptMemory(now=lambda: moment)
        with tempfile.TemporaryDirectory() as directory:
            path = memory.save(directory, "Original words", 30)
            contents = path.read_text(encoding="utf-8").replace(
                "Original words", "A longer externally edited transcription"
            )
            path.write_text(contents, encoding="utf-8")
            entry = memory.entries([directory])[0]

        self.assertEqual(entry.text, "A longer externally edited transcription")
        self.assertEqual(entry.word_count, 5)

    def test_stats_include_speaking_rate(self) -> None:
        moment = datetime(2026, 12, 3, 14, 25, 30, tzinfo=timezone.utc)
        memory = TranscriptMemory(now=lambda: moment)
        with tempfile.TemporaryDirectory() as directory:
            memory.save(directory, "one two three four", 2)
            memory.save(directory, "five six", 1)
            entries = memory.entries([directory])
            stats = memory.stats(entries, today=date(2026, 12, 3))

        self.assertEqual(stats.today.dictations, 2)
        self.assertEqual(stats.today.words, 6)
        self.assertEqual(stats.today.seconds, 3)
        self.assertEqual(stats.today.words_per_minute, 120)

    def test_scans_user_subfolders_and_archive(self) -> None:
        moment = datetime(2026, 12, 3, 14, 25, 30, tzinfo=timezone.utc)
        memory = TranscriptMemory(now=lambda: moment)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            nested = root / "Project"
            nested.mkdir()
            memory.save(nested, "Nested note", 2)

            self.assertEqual(len(memory.entries([root])), 1)

    def test_auto_archive_moves_old_root_notes_but_never_deletes(self) -> None:
        moment = datetime(2026, 1, 1, 9, 0, 0, tzinfo=timezone.utc)
        memory = TranscriptMemory(now=lambda: moment)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = memory.save(root, "Keep this forever", 5)
            moved = memory.archive_older_than(root, 30, today=date(2026, 3, 1))
            archived = root / "Archive" / original.name

            self.assertEqual(moved, 1)
            self.assertFalse(original.exists())
            self.assertTrue(archived.exists())
            self.assertEqual(memory.entries([root])[0].text, "Keep this forever")


if __name__ == "__main__":
    unittest.main()
