"""Convert recorded speech into the two mouth states used by PNG characters."""
from array import array
import io
import math
import sys
import wave

MOUTH_WINDOW_MS = 35
EXPRESSION_HOLD_MS = 5000


def mouth_track(wav_bytes):
    """Return one open/closed state per fixed window of a PCM WAV."""
    rms = []
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as stream:
            width = stream.getsampwidth()
            rate = stream.getframerate()
            if not 1 <= width <= 4 or rate <= 0:
                return ()
            full_scale = 1 << (8 * width - 1)
            index = 0
            while stream.tell() < stream.getnframes():
                index += 1
                end = index * MOUTH_WINDOW_MS * rate // 1000
                frames = stream.readframes(max(1, end - stream.tell()))
                if not frames:
                    break
                if width == 1:
                    samples = (value - 128 for value in frames)
                elif width == 3:
                    samples = (int.from_bytes(frames[i:i+3], "little", signed=True)
                               for i in range(0, len(frames), 3))
                else:
                    samples = array("h" if width == 2 else "i")
                    samples.frombytes(frames)
                    if sys.byteorder != "little":
                        samples.byteswap()
                energy = sum(value * value for value in samples)
                rms.append(math.sqrt(energy / (len(frames) // width)) / full_scale)
    except (EOFError, OSError, ValueError, wave.Error):
        return ()
    if not rms:
        return ()
    levels = sorted(rms)
    reference = levels[round((len(levels) - 1) * 0.90)]
    noise_floor = max(0.008, min(reference * 0.16, 0.055))
    opened = False
    result = []
    for index, level in enumerate(rms):
        # A local peak lets weaker syllables and pauses close the mouth
        # during a long sentence with no completely silent gaps.
        local_peak = max(rms[max(0, index - 3):index + 4])
        threshold = max(noise_floor, local_peak * 0.55)
        opened = level >= threshold * (0.72 if opened else 1.0)
        result.append(opened)
    return tuple(result)


def mouth_at(track, position_ms):
    index = position_ms // MOUTH_WINDOW_MS
    return bool(0 <= index < len(track) and track[index])
