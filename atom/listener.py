"""The speech model, alone in its own process. When it quits, the Mac gets all of its memory back at once."""

import json
import os
import struct
import sys
from pathlib import Path


def main() -> None:
    answers = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)  # anything the speech library prints must not mix with the answers

    def tell(**what) -> None:
        answers.write(json.dumps(what) + "\n")
        answers.flush()

    home = Path(sys.argv[1])
    import numpy as np
    import sherpa_onnx

    model = sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=str(home / "encoder.int8.onnx"), decoder=str(home / "decoder.int8.onnx"),
        joiner=str(home / "joiner.int8.onnx"), tokens=str(home / "tokens.txt"),
        model_type="nemo_transducer", num_threads=4,
    )
    tell(ready=True)
    while len(size := sys.stdin.buffer.read(4)) == 4:  # it ends when Atom lets go, or quits
        sound = sys.stdin.buffer.read(struct.unpack("<I", size)[0])
        stream = model.create_stream()
        stream.accept_waveform(16_000, np.frombuffer(sound, np.int16).astype(np.float32) / 32768)
        model.decode_stream(stream)
        tell(text=stream.result.text.strip())


if __name__ == "__main__":
    main()
