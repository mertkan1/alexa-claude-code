"""A stand-in voice engine: writes one second of a tone as 16-bit WAV to the path given."""
import math
import struct
import sys
import wave

sys.stdin.read()
with wave.open(sys.argv[1], "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(22050)
    w.writeframes(b"".join(struct.pack("<h", int(3000 * math.sin(i / 8))) for i in range(22050)))
