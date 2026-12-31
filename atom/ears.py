"""Atom's ears: speech into English text, entirely on this Mac.

The model is NVIDIA's Parakeet TDT 0.6B v2, run by sherpa-onnx in a process of its own
that lives only while the owner is talking. Sound is never saved or sent anywhere.
"""

import hashlib
import json
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

import httpx

RATE = 16_000
LONGEST = 300  # seconds
REST = 60  # seconds without speech before the model leaves memory. It loads again while the owner speaks
FOLDER = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"
URL = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{FOLDER}.tar.bz2"
SHA = "32138e576b4f074155bb3c51f3a7c242c741948b5fce2c6e670cfbf43ccd4775"
FILES = ["encoder.int8.onnx", "encoder.int8.weights", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt",
         "ort.config"]


class EarsError(Exception):
    """Speech can't be used now. The message is for the owner."""


class Ears:
    size_mb = 480
    rest = REST
    listener = (sys.executable, "-m", "atom.listener")

    def __init__(self, data_dir: Path, sha: str = SHA, transport: httpx.BaseTransport | None = None):
        self.home = Path(data_dir) / "speech"
        self.sha, self.transport = sha, transport
        self._lock, self._model, self._used = threading.Lock(), None, 0.0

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
        sound = sound[:len(sound) // 2 * 2]
        if len(sound) < RATE // 5 * 2:
            return ""
        with self._lock:
            model = self._load()
            try:
                model.stdin.write(struct.pack("<I", len(sound)) + sound)
                model.stdin.flush()
                return json.loads(model.stdout.readline())["text"]
            except (OSError, ValueError, KeyError) as e:
                self._let_go()
                raise EarsError("The speech model stopped before it finished. Please say that again.") from e

    def _load(self) -> subprocess.Popen:
        self._used = time.monotonic()
        if self._model is None or self._model.poll() is not None:
            self._let_go()
            self._model = subprocess.Popen([*self.listener, str(self.home / FOLDER)], stdin=subprocess.PIPE,
                                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            if b'"ready": true' not in self._model.stdout.readline():
                self._let_go()
                raise EarsError("I couldn't start the speech model.")
            self._rest_later(self.rest)
        return self._model

    def _let_go(self) -> None:
        if self._model:
            self._model.kill()
            self._model.communicate()
            self._model = None

    def _rest_later(self, seconds: float) -> None:
        timer = threading.Timer(seconds, self._rest)
        timer.daemon = True
        timer.start()

    def _rest(self) -> None:
        with self._lock:
            left = self.rest - (time.monotonic() - self._used)
            if left > 0:
                self._rest_later(left + 0.05)
            else:
                self._let_go()
