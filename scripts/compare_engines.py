"""Compare speech engines on this PC with the same recordings.

Usage (from a source checkout with the virtual environment active):

    python scripts/compare_engines.py --model-dir .models clip1.wav clip2.wav \
        --models base.en small.en parakeet-tdt-0.6b-v2

For each WAV file, an optional text file with the same name (clip1.txt)
holding what was actually said adds a word error rate. Nothing is uploaded;
models download once into --model-dir.
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from smoke_model import load_wave  # noqa: E402

from wordwright.hardware import detect_hardware, resolve  # noqa: E402
from wordwright.transcription import LocalTranscriber  # noqa: E402


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.casefold())


def word_error_rate(reference: str, hypothesis: str) -> float:
    ref, hyp = words(reference), words(hypothesis)
    if not ref:
        return 0.0
    previous = list(range(len(hyp) + 1))
    for i, ref_word in enumerate(ref, 1):
        current = [i]
        for j, hyp_word in enumerate(hyp, 1):
            current.append(
                min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ref_word != hyp_word))
            )
        previous = current
    return previous[-1] / len(ref)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("audio", nargs="+", type=Path, help="16-bit PCM WAV files")
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument(
        "--models", nargs="+", default=["base.en", "small.en", "parakeet-tdt-0.6b-v2"]
    )
    args = parser.parse_args()

    profile = detect_hardware()
    print(f"PC: {profile.describe()}\n")
    clips = [(path, load_wave(path)) for path in args.audio]
    total_audio = sum(samples.size for _, samples in clips) / 16_000

    print(f"{'model':<34}{'load s':>8}{'speed':>10}{'WER':>8}")
    for choice in args.models:
        plan = resolve(choice, profile)
        transcriber = LocalTranscriber(
            plan.model,
            plan.device,
            plan.compute_type,
            download_root=args.model_dir,
            cpu_threads=profile.cpu_threads,
            beam_size=plan.beam_size,
        )
        started = time.perf_counter()
        try:
            transcriber.load()
        except Exception as exc:  # A model this build cannot run.
            print(f"{plan.label:<34}  unavailable: {exc}")
            continue
        load_seconds = time.perf_counter() - started
        elapsed = 0.0
        errors: list[float] = []
        for path, samples in clips:
            started = time.perf_counter()
            text = transcriber.transcribe(samples)
            elapsed += time.perf_counter() - started
            reference = path.with_suffix(".txt")
            if reference.is_file():
                errors.append(word_error_rate(reference.read_text(encoding="utf-8"), text))
        speed = f"{elapsed / total_audio:.2f}x"
        wer = f"{100 * sum(errors) / len(errors):.1f}%" if errors else "-"
        print(f"{transcriber.active_label:<34}{load_seconds:>8.1f}{speed:>10}{wer:>8}")
    print("\nSpeed is processing time divided by audio length: lower is faster.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
