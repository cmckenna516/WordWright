from __future__ import annotations

import io
import tarfile
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

from wordwright import parakeet
from wordwright.transcription import LocalTranscriber


def fake_archive(extra: dict[str, bytes] | None = None) -> bytes:
    files = {
        f"{parakeet._ARCHIVE_NAME}/{name}": b"x" for name in parakeet._REQUIRED_FILES
    }
    files[f"{parakeet._ARCHIVE_NAME}/test_wavs/0.wav"] = b"not needed"
    files.update(extra or {})
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:bz2") as bundle:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            bundle.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class FakeRecognizer:
    def __init__(self, **kwargs) -> None:
        self.kwargs = kwargs
        self.samples = None

    def create_stream(self):
        recognizer = self

        class Stream:
            result = SimpleNamespace(text=" Hello from Parakeet. ")

            def accept_waveform(self, rate, samples):
                recognizer.samples = (rate, samples)

        return Stream()

    def decode_stream(self, stream) -> None:
        pass


class ParakeetDownloadTests(unittest.TestCase):
    def test_downloads_once_and_keeps_only_model_files(self) -> None:
        calls = []

        def opener(url):
            calls.append(url)
            return FakeResponse(fake_archive({"../escape.txt": b"nope"}))

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = parakeet.ensure_model(root, opener)
            again = parakeet.ensure_model(root, opener)
            names = sorted(path.name for path in folder.iterdir())
            escaped = (root.parent / "escape.txt").exists() or (root / "escape.txt").exists()
            leftovers = sorted(path.name for path in root.iterdir())

        self.assertEqual(folder, again)
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].startswith("https://github.com/k2-fsa/sherpa-onnx/"))
        self.assertEqual(names, sorted(parakeet._REQUIRED_FILES))
        self.assertFalse(escaped)
        self.assertEqual(leftovers, [parakeet._ARCHIVE_NAME])

    def test_incomplete_archive_is_rejected(self) -> None:
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:bz2"):
            pass
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(RuntimeError):
                parakeet.ensure_model(
                    Path(directory), lambda url: FakeResponse(buffer.getvalue())
                )
            self.assertFalse(parakeet.is_downloaded(Path(directory)))


class ParakeetModelTests(unittest.TestCase):
    def test_transcribes_in_memory_audio(self) -> None:
        created = []

        def factory(**kwargs):
            created.append(FakeRecognizer(**kwargs))
            return created[0]

        model = parakeet.ParakeetModel(Path("models"), 6, factory)
        text = model.transcribe(np.zeros(16_000, dtype=np.float32))

        self.assertEqual(text, "Hello from Parakeet.")
        self.assertEqual(created[0].kwargs["model_type"], "nemo_transducer")
        self.assertEqual(created[0].kwargs["num_threads"], 6)
        self.assertEqual(created[0].samples[0], 16_000)
        self.assertEqual(model.transcribe(np.empty(0, dtype=np.float32)), "")

    def test_local_transcriber_routes_parakeet_models(self) -> None:
        class FakeParakeet:
            def __init__(self, folder, threads) -> None:
                self.threads = threads

            def transcribe(self, samples):
                return "Routed."

        with tempfile.TemporaryDirectory() as directory, mock.patch.object(
            parakeet, "ensure_model", return_value=Path(directory)
        ), mock.patch.object(parakeet, "ParakeetModel", FakeParakeet):
            transcriber = LocalTranscriber(
                parakeet.PARAKEET_MODEL,
                "cpu",
                "int8",
                download_root=Path(directory),
                cpu_threads=8,
                vocabulary_provider=lambda: ["Ignored"],
            )
            transcriber.load()
            text = transcriber.transcribe(np.zeros(8_000, dtype=np.float32))

        self.assertEqual(text, "Routed.")
        self.assertEqual(transcriber._model.threads, 8)


if __name__ == "__main__":
    unittest.main()
