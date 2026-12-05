"""Typing-speed calibration for Memory's time-saved figure.

Speaking speed comes from real dictations, so typing speed should come from
the same kind of work: composing your own words, not copying a passage. Words
are counted the same way Memory counts dictated words (whitespace-separated),
rather than the five-character "standard word" of typing tests, so the two
speeds compare directly.
"""

from __future__ import annotations

TEST_SECONDS = 60
MINIMUM_SECONDS = 20
MINIMUM_WORDS = 10

PROMPTS = (
    "Describe what you are working on this week and what is getting in the way.",
    "Write a short message to a friend about something you did recently.",
    "Explain how you would teach someone a skill you know well.",
    "Describe your ideal workday from the moment you wake up.",
    "Write down a decision you made recently and why you made it.",
)


def count_words(text: str) -> int:
    return len(text.split())


def words_per_minute(text: str, elapsed_seconds: float) -> float | None:
    """Return typing speed, or None when the sample is too short to trust."""

    words = count_words(text)
    if elapsed_seconds < MINIMUM_SECONDS or words < MINIMUM_WORDS:
        return None
    return words * 60 / elapsed_seconds


def format_saved(seconds: float | None) -> str:
    """Plain-language time saved, honest when dictation was slower."""

    if seconds is None:
        return "Calibrate typing to see time saved"
    minutes = abs(seconds) / 60
    if minutes >= 90:
        amount = f"{minutes / 60:.1f} h"
    elif minutes >= 1:
        amount = f"{minutes:.0f} min"
    else:
        amount = f"{abs(seconds):.0f} s"
    return f"≈ {amount} saved vs typing" if seconds >= 0 else f"≈ {amount} slower than typing"
