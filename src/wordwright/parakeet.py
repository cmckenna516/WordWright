"""NVIDIA Parakeet TDT speech recognition through sherpa-onnx.

Parakeet is an English transducer model that is faster than Whisper on a CPU
and, through ONNX Runtime, has native Windows ARM64 builds. That makes it the
engine for Snapdragon PCs, where faster-whisper's CTranslate2 only runs under
x64 emulation.

The model is the int8 ONNX export published by the sherpa-onnx project. It is
downloaded once into Wordwright's model folder, then always loaded from disk.
Audio and text never leave the PC.
"""

from __future__ import annotations

import logging
import shutil
import tarfile
import tempfile
import urllib.request
from pathlib import Path
from typing import Any, Callable

import numpy as np

LOGGER = logging.getLogger(__name__)

PARAKEET_MODEL = "parakeet-tdt-0.6b-v2"
_ARCHIVE_NAME = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"
_DOWNLOAD_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
    f"{_ARCHIVE_NAME}.tar.bz2"
)
_REQUIRED_FILES = ("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt")
# Bounds the download so a wrong or hijacked URL cannot fill the disk.
_MAX_DOWNLOAD_BYTES = 1_000_000_000


def is_parakeet(model_name: str) -> bool:
    return model_name.startswith("parakeet")


def available() -> bool:
    try:
        import sherpa_onnx  # noqa: F401
    except Exception:
        return False
    return True


def model_directory(download_root: Path) -> Path:
    return download_root / _ARCHIVE_NAME


def is_downloaded(download_root: Path) -> bool:
    folder = model_directory(download_root)
    return all((folder / name).is_file() for name in _REQUIRED_FILES)


def ensure_model(
    download_root: Path,
    opener: Callable[[str], Any] = urllib.request.urlopen,
) -> Path:
    """Download and unpack the model once; afterwards only check the files."""

    folder = model_directory(download_root)
    if is_downloaded(download_root):
        return folder
    download_root.mkdir(parents=True, exist_ok=True)
    LOGGER.info("Downloading the Parakeet speech model (about 480 MB, first use only)")
    with tempfile.TemporaryDirectory(dir=download_root) as scratch:
        archive = Path(scratch) / f"{_ARCHIVE_NAME}.tar.bz2"
        received = 0
        with opener(_DOWNLOAD_URL) as response, archive.open("wb") as handle:
            while True:
                chunk = response.read(1 << 20)
                if not chunk:
                    break
                received += len(chunk)
                if received > _MAX_DOWNLOAD_BYTES:
                    raise RuntimeError("The Parakeet download was larger than expected.")
                handle.write(chunk)
        staging = Path(scratch) / "unpacked"
        staging.mkdir()
        with tarfile.open(archive, "r:bz2") as bundle:
            members = [
                member
                for member in bundle.getmembers()
                if member.isfile() and Path(member.name).name in _REQUIRED_FILES
            ]
            for member in members:
                # Flatten to the file name: nothing in the archive can choose
                # where it is written.
                member.name = Path(member.name).name
                bundle.extract(member, staging, filter="data")
        if not all((staging / name).is_file() for name in _REQUIRED_FILES):
            raise RuntimeError("The Parakeet download is missing model files.")
        if folder.exists():
            shutil.rmtree(folder)
        staging.replace(folder)
    return folder


class ParakeetModel:
    """A loaded Parakeet recognizer with a plain ``transcribe`` method."""

    def __init__(
        self,
        folder: Path,
        threads: int,
        recognizer_factory: Callable[..., Any] | None = None,
    ) -> None:
        if recognizer_factory is None:
            import sherpa_onnx

            recognizer_factory = sherpa_onnx.OfflineRecognizer.from_transducer
        self._recognizer = recognizer_factory(
            encoder=str(folder / "encoder.int8.onnx"),
            decoder=str(folder / "decoder.int8.onnx"),
            joiner=str(folder / "joiner.int8.onnx"),
            tokens=str(folder / "tokens.txt"),
            num_threads=max(1, threads),
            sample_rate=16_000,
            feature_dim=80,
            decoding_method="greedy_search",
            model_type="nemo_transducer",
        )

    def transcribe(self, samples: np.ndarray) -> str:
        if samples.size == 0:
            return ""
        stream = self._recognizer.create_stream()
        stream.accept_waveform(16_000, np.ascontiguousarray(samples, dtype=np.float32))
        self._recognizer.decode_stream(stream)
        return str(stream.result.text).strip()
