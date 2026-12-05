from __future__ import annotations

import unittest

from wordwright import calibration


class CalibrationTests(unittest.TestCase):
    def test_counts_words_the_same_way_memory_does(self) -> None:
        text = "One two three four five six seven eight nine ten eleven twelve"
        self.assertAlmostEqual(calibration.words_per_minute(text, 30), 24.0)

    def test_rejects_samples_too_short_to_trust(self) -> None:
        self.assertIsNone(calibration.words_per_minute("a b c d e f g h i j", 10))
        self.assertIsNone(calibration.words_per_minute("too few words", 60))

    def test_formats_time_saved_honestly(self) -> None:
        self.assertEqual(
            calibration.format_saved(None), "Calibrate typing to see time saved"
        )
        self.assertEqual(calibration.format_saved(45), "≈ 45 s saved vs typing")
        self.assertEqual(calibration.format_saved(600), "≈ 10 min saved vs typing")
        self.assertEqual(calibration.format_saved(-120), "≈ 2 min slower than typing")
        self.assertEqual(calibration.format_saved(3 * 3600), "≈ 3.0 h saved vs typing")


if __name__ == "__main__":
    unittest.main()
