from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from wordwright.settings import SettingsStore, memory_folder_labels, parse_vocabulary


class SettingsStoreTests(unittest.TestCase):
    def test_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = SettingsStore(Path(directory) / "settings.json")
            settings = store.snapshot()

        self.assertEqual(settings.vocabulary, ())
        self.assertEqual(settings.model_choice, "auto")
        self.assertEqual(settings.hotkey, "ctrl+shift+space")
        self.assertEqual(settings.hold_hotkey, "ctrl+alt")
        self.assertIsNone(settings.microphone_device)
        self.assertEqual(settings.memory_folders, ())
        self.assertIsNone(settings.memory_folder)
        self.assertIsNone(settings.memory_archive_days)

    def test_typing_calibration_keeps_latest_samples_and_persists(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            store = SettingsStore(path)
            self.assertIsNone(store.snapshot().typing_wpm)
            for wpm in (40, 50, 60, 70, 80, 90):
                store.add_typing_sample(wpm)
            reloaded = SettingsStore(path).snapshot()
            store.clear_typing_samples()
            cleared = SettingsStore(path).snapshot()

        self.assertEqual(reloaded.typing_wpm_samples, (50.0, 60.0, 70.0, 80.0, 90.0))
        self.assertAlmostEqual(reloaded.typing_wpm, 70.0)
        self.assertIsNone(cleared.typing_wpm)

    def test_rejects_implausible_typing_speed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = SettingsStore(Path(directory) / "settings.json")
            with self.assertRaises(ValueError):
                store.add_typing_sample(900)
            path = Path(directory) / "bad.json"
            path.write_text(json.dumps({"typing_wpm_samples": [3000], "model_choice": "base.en"}))
            settings = SettingsStore(path).snapshot()

        self.assertEqual(settings.typing_wpm_samples, ())
        self.assertEqual(settings.model_choice, "base.en")

    def test_updates_are_persisted(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            SettingsStore(path).update(
                show_overlay_always=False,
                overlay_position="bottom_center",
                model_choice="base.en",
                vocabulary=["Trace3", "Glean"],
                microphone_device="WASAPI::Headset Microphone",
            )
            settings = SettingsStore(path).snapshot()

        self.assertFalse(settings.show_overlay_always)
        self.assertEqual(settings.overlay_position, "bottom_center")
        self.assertEqual(settings.model_choice, "base.en")
        self.assertEqual(settings.vocabulary, ("Trace3", "Glean"))
        self.assertEqual(settings.microphone_device, "WASAPI::Headset Microphone")

    def test_rejects_blank_microphone_name(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = SettingsStore(Path(directory) / "settings.json")
            with self.assertRaises(ValueError):
                store.update(microphone_device="  ")

    def test_shortcut_is_validated_and_persisted(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            store = SettingsStore(path)
            self.assertEqual(store.snapshot().hotkey, "ctrl+shift+space")
            with self.assertRaises(ValueError):
                store.update(hotkey="space")
            store.update(hotkey="ctrl+shift+d")
            self.assertEqual(SettingsStore(path).snapshot().hotkey, "ctrl+shift+d")

    def test_hold_shortcut_is_validated_and_persisted(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            store = SettingsStore(path)
            with self.assertRaises(ValueError):
                store.update(hold_hotkey="alt")
            store.update(hold_hotkey="win+alt")
            self.assertEqual(SettingsStore(path).snapshot().hold_hotkey, "win+alt")

    def test_overlapping_shortcuts_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = SettingsStore(Path(directory) / "settings.json")
            with self.assertRaisesRegex(ValueError, "overlaps"):
                store.update(hotkey="ctrl+alt+space")

    def test_legacy_default_is_migrated_away_from_new_hold_chord(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            path.write_text(json.dumps({"hotkey": "ctrl+alt+space"}), encoding="utf-8")
            settings = SettingsStore(path).snapshot()

        self.assertEqual(settings.hotkey, "ctrl+shift+space")
        self.assertEqual(settings.hold_hotkey, "ctrl+alt")

    def test_rejects_unknown_model(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = SettingsStore(Path(directory) / "settings.json")
            with self.assertRaises(ValueError):
                store.update(model_choice="gigantic")

    def test_rejects_overlong_vocabulary_terms(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = SettingsStore(Path(directory) / "settings.json")
            with self.assertRaises(ValueError):
                store.update(vocabulary=["x" * 61])

    def test_one_bad_value_does_not_reset_other_settings(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            path.write_text(
                json.dumps(
                    {
                        "overlay_position": "bottom_center",
                        "model_choice": "no-such-model",
                        "vocabulary": ["Wordwright"],
                        "mind_map_enabled": False,
                    }
                ),
                encoding="utf-8",
            )
            settings = SettingsStore(path).snapshot()

        self.assertEqual(settings.overlay_position, "bottom_center")
        self.assertEqual(settings.model_choice, "auto")
        self.assertEqual(settings.vocabulary, ("Wordwright",))

    def test_memory_destinations_can_be_added_switched_and_disabled(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            first = Path(directory) / "Work"
            second = Path(directory) / "Personal"
            first.mkdir()
            second.mkdir()
            store = SettingsStore(path)

            store.add_memory_folder(first)
            store.add_memory_folder(second)
            self.assertEqual(store.snapshot().memory_folder, str(second))
            store.set_memory_destination(str(first))
            self.assertEqual(store.snapshot().memory_folder, str(first))
            store.set_memory_destination(None)

            loaded = SettingsStore(path).snapshot()

        self.assertEqual(loaded.memory_folders, (str(first), str(second)))
        self.assertIsNone(loaded.memory_folder)

    def test_forgetting_memory_folder_never_deletes_it(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "Memory"
            folder.mkdir()
            note = folder / "keep.md"
            note.write_text("keep", encoding="utf-8")
            store = SettingsStore(Path(directory) / "settings.json")
            store.add_memory_folder(folder)

            store.remove_memory_folder(str(folder))

            self.assertTrue(note.exists())
            self.assertEqual(store.snapshot().memory_folders, ())
            self.assertIsNone(store.snapshot().memory_folder)

    def test_memory_folder_must_be_remembered_before_selection(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = SettingsStore(Path(directory) / "settings.json")
            with self.assertRaises(ValueError):
                store.set_memory_destination(str(Path(directory) / "unknown"))

    def test_auto_archive_is_optional_and_validated(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = SettingsStore(Path(directory) / "settings.json")
            store.update(memory_archive_days=90)
            self.assertEqual(store.snapshot().memory_archive_days, 90)
            with self.assertRaises(ValueError):
                store.update(memory_archive_days=0)

    def test_old_history_settings_migrate_to_memory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            folder = str(Path(directory) / "History")
            path.write_text(
                json.dumps(
                    {
                        "history_enabled": True,
                        "history_folder": folder,
                        "history_folders": [folder],
                    }
                ),
                encoding="utf-8",
            )

            settings = SettingsStore(path).snapshot()

        self.assertEqual(settings.memory_folders, (folder,))
        self.assertEqual(settings.memory_folder, folder)


class MemoryFolderLabelTests(unittest.TestCase):
    def test_duplicate_leaf_names_include_the_parent(self) -> None:
        folders = (r"C:\Work\Notes", r"D:\Personal\Notes")
        labels = memory_folder_labels(folders)

        self.assertNotEqual(labels[folders[0]], labels[folders[1]])

class VocabularyParsingTests(unittest.TestCase):
    def test_splits_lines_and_commas_and_drops_duplicates(self) -> None:
        self.assertEqual(
            parse_vocabulary("Trace3\nGlean, n8n\n\n  trace3 \nCopilot  Studio"),
            ("Trace3", "Glean", "n8n", "Copilot Studio"),
        )


if __name__ == "__main__":
    unittest.main()
