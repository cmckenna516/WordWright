from __future__ import annotations

import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

from wordwright.memory import TranscriptMemory


class TranscriptMemoryTests(unittest.TestCase):
    def test_appends_each_transcription_to_one_daily_markdown_file(self) -> None:
        moment = datetime(2026, 12, 3, 14, 25, 30, tzinfo=timezone.utc)
        memory = TranscriptMemory(now=lambda: moment)
        with tempfile.TemporaryDirectory() as directory:
            first = memory.save(directory, "Testing one, two, three.", 12.5)
            second = memory.save(directory, "A short follow-up.", 3)
            path = first
            contents = path.read_text(encoding="utf-8")

        self.assertEqual(first, second)
        self.assertEqual(path.name, "2026-12-03.md")
        self.assertEqual(contents.count("# Thursday, December 3, 2026"), 1)
        self.assertEqual(contents.count("<!-- wordwright-entry:"), 2)
        self.assertIn("Testing one, two, three.", contents)
        self.assertIn("A short follow-up.", contents)

    def test_entries_remain_individual_inside_the_daily_file(self) -> None:
        moment = datetime(2026, 12, 3, 14, 25, 30, tzinfo=timezone.utc)
        memory = TranscriptMemory(now=lambda: moment)
        with tempfile.TemporaryDirectory() as directory:
            memory.save(directory, "First", 1)
            memory.save(directory, "Second", 2)
            entries = memory.entries([directory])
            texts = [memory.text(entry) for entry in entries]

        self.assertEqual(len(entries), 2)
        self.assertCountEqual(texts, ["First", "Second"])

    def test_records_processing_time_and_reads_it_back(self) -> None:
        moment = datetime(2026, 12, 3, 14, 25, 30, tzinfo=timezone.utc)
        memory = TranscriptMemory(now=lambda: moment)
        with tempfile.TemporaryDirectory() as directory:
            path = memory.save(
                directory, "Timed words here", 6, processing_seconds=1.25, model="base.en · CPU"
            )
            memory.save(directory, "Untimed", 2)
            entries = memory.entries([directory])
            contents = path.read_text(encoding="utf-8")

        self.assertIn('"model":"base.en \\u00b7 CPU"', contents)

        by_words = {entry.word_count: entry for entry in entries}
        self.assertAlmostEqual(by_words[3].processing_seconds, 1.25)
        self.assertEqual(by_words[1].processing_seconds, 0.0)

    def test_time_saved_compares_typing_with_speaking_and_waiting(self) -> None:
        moment = datetime(2026, 12, 3, 14, 25, 30, tzinfo=timezone.utc)
        memory = TranscriptMemory(now=lambda: moment)
        with tempfile.TemporaryDirectory() as directory:
            # 120 words spoken in 40 s plus a 5 s wait for text.
            memory.save(directory, " ".join(["word"] * 120), 40, processing_seconds=5)
            stats = memory.stats(memory.entries([directory]), today=date(2026, 12, 3))

        # Typing 120 words at 60 words/min takes 120 s, so 75 s are saved.
        self.assertAlmostEqual(stats.all_time.seconds_saved(60), 75)
        # A fast typist can come out behind, and the figure says so.
        self.assertAlmostEqual(stats.all_time.seconds_saved(200), 36 - 45)
        self.assertIsNone(stats.all_time.seconds_saved(None))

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

    def test_save_never_appends_to_an_unrelated_obsidian_daily_note(self) -> None:
        moment = datetime(2026, 12, 3, 14, 25, 30, tzinfo=timezone.utc)
        memory = TranscriptMemory(now=lambda: moment)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            unrelated = root / "2026-12-03.md"
            unrelated.write_text("# Personal daily note\n", encoding="utf-8")

            saved = memory.save(root, "Wordwright text", 2)

            self.assertEqual(saved.name, "2026-12-03 Wordwright.md")
            self.assertEqual(
                unrelated.read_text(encoding="utf-8"), "# Personal daily note\n"
            )

    def test_preview_loads_text_lazily(self) -> None:
        moment = datetime(2026, 12, 3, 14, 25, 30, tzinfo=timezone.utc)
        memory = TranscriptMemory(now=lambda: moment)
        with tempfile.TemporaryDirectory() as directory:
            path = memory.save(directory, "Original words", 30)
            entry = memory.entries([directory])[0]

            self.assertIsNone(entry.inline_text)
            self.assertIsNotNone(entry.body_start)
            self.assertEqual(memory.text(entry), "Original words")
            self.assertTrue(path.exists())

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
            self.assertEqual(memory.text(memory.entries([root])[0]), "Keep this forever")

    def test_reads_v050_one_file_per_transcription_notes(self) -> None:
        memory = TranscriptMemory()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "2026-12-03 14-25-30.md"
            path.write_text(
                "---\n"
                "wordwright: true\n"
                "captured_at: 2026-12-03T14:25:30+00:00\n"
                "duration_seconds: 5.000\n"
                "word_count: 3\n"
                "---\n\n"
                "An older note\n",
                encoding="utf-8",
            )

            entries = memory.entries([directory])

        self.assertEqual(len(entries), 1)
        self.assertEqual(memory.text(entries[0]), "An older note")

    def test_auto_archive_never_moves_unrelated_obsidian_daily_notes(self) -> None:
        memory = TranscriptMemory()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            unrelated = root / "2026-01-01.md"
            unrelated.write_text("# My ordinary Obsidian daily note\n", encoding="utf-8")

            moved = memory.archive_older_than(root, 30, today=date(2026, 3, 1))

            self.assertEqual(moved, 0)
            self.assertTrue(unrelated.exists())


if __name__ == "__main__":
    unittest.main()
