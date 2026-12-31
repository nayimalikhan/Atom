"""Atom's ears: speech into English text, entirely on this Mac.

The model is NVIDIA's Parakeet TDT 0.6B v2, run by sherpa-onnx. Sound is never saved or sent anywhere.
"""

import hashlib
import shutil
import tarfile
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

import httpx

RATE = 16_000
LONGEST = 300  # seconds
REST = 180  # seconds without speech before the model leaves memory
FOLDER = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"
URL = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{FOLDER}.tar.bz2"
SHA = "32138e576b4f074155bb3c51f3a7c242c741948b5fce2c6e670cfbf43ccd4775"
FILES = ["encoder.int8.onnx", "encoder.int8.weights", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt",
         "ort.config"]


class EarsError(Exception):
    """Speech can't be used now. The message is for the owner."""


class Ears:
    size_mb = 480

    def __init__(self, data_dir: Path, sha: str = SHA, transport: httpx.BaseTransport | None = None):
        self.home = Path(data_dir) / "speech"
        self.sha, self.transport = sha, transport
        self._lock, self._model, self._timer, self._used = threading.Lock(), None, None, 0.0

    @property
    def ready(self) -> bool:
        return (self.home / FOLDER).is_dir()

    def install(self, progress: Callable[[int], None]) -> None:
        """Download the model once, check it is the expected file, and unpack only what is needed."""
        self.home.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.home) as work:
            package, unpacked = Path(work) / "package", Path(work) / FOLDER
            unpacked.mkdir()
            try:
                self._download(package, progress)
                with tarfile.open(package, "r:bz2") as tar:
                    for item in tar:
                        folder, _, name = item.name.removeprefix("./").partition("/")
                        if folder == FOLDER and name in FILES and item.isfile():
                            with (unpacked / name).open("wb") as out:
                                shutil.copyfileobj(tar.extractfile(item), out)
            except httpx.HTTPError as e:
                raise EarsError("The speech download didn't finish. Check the internet and try again.") from e
            except (OSError, tarfile.TarError, EOFError) as e:
                raise EarsError("I couldn't unpack the speech download. Check there is 2 GB free.") from e
            if {p.name for p in unpacked.iterdir()} != set(FILES):
                raise EarsError("The speech download was missing a part, so I threw it away.")
            if not self.ready:
                unpacked.rename(self.home / FOLDER)
        progress(100)

    def _download(self, package: Path, progress: Callable[[int], None]) -> None:
        seen, digest, last = 0, hashlib.sha256(), -1
        with (httpx.Client(transport=self.transport, follow_redirects=True, timeout=30) as http,
              http.stream("GET", URL) as response, package.open("wb") as out):
            response.raise_for_status()
            total = int(response.headers.get("content-length", 0)) or self.size_mb * 1_000_000
            for piece in response.iter_bytes(1 << 20):
                out.write(piece)
                digest.update(piece)
                seen += len(piece)
                if (percent := min(95, seen * 95 // total)) != last:
                    progress(last := percent)
        if digest.hexdigest() != self.sha:
            raise EarsError("The speech download isn't the file I expected, so I threw it away.")

    def warm(self) -> None:
        """Load the model while the owner is still speaking, so the words come back sooner."""
        with self._lock:
            self._load()

    def hear(self, sound: bytes) -> str:
        """`sound` is 16-bit, one channel, 16,000 samples a second."""
        import numpy as np

        samples = np.frombuffer(sound[:len(sound) // 2 * 2], np.int16).astype(np.float32) / 32768
        if len(samples) < RATE // 5:
            return ""
        with self._lock:
            model = self._load()
            stream = model.create_stream()
            stream.accept_waveform(RATE, samples)
            model.decode_stream(stream)
            return stream.result.text.strip()

    def _load(self):
        self._used = time.monotonic()
        if self._model is None:
            import sherpa_onnx

            home = self.home / FOLDER
            try:
                self._model = sherpa_onnx.OfflineRecognizer.from_transducer(
                    encoder=str(home / "encoder.int8.onnx"), decoder=str(home / "decoder.int8.onnx"),
                    joiner=str(home / "joiner.int8.onnx"), tokens=str(home / "tokens.txt"),
                    model_type="nemo_transducer", num_threads=4,
                )
            except Exception as e:
                raise EarsError("I couldn't start the speech model.") from e
            self._rest_later(REST)
        return self._model

    def _rest_later(self, seconds: float) -> None:
        self._timer = threading.Timer(seconds, self._rest)
        self._timer.daemon = True
        self._timer.start()

    def _rest(self) -> None:
        with self._lock:
            left = REST - (time.monotonic() - self._used)
            if left > 1:
                self._rest_later(left)
            else:
                self._model = None
