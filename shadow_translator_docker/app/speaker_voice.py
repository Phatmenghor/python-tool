"""Pick a matching male, female or child voice per cue from the original speech pitch."""
from array import array
from statistics import median
import wave

MALE_MAX_HZ = 165.0
CHILD_MIN_HZ = 270.0
MIN_VOICED_FRAMES = 6


def _numpy():
    try:
        import numpy
    except ImportError:
        return None
    return numpy


def estimate_f0(samples, rate, np):
    """Median fundamental frequency of the voiced frames, or None when unvoiced."""
    frame, hop = int(rate * 0.04), int(rate * 0.02)
    lo, hi = int(rate / 400), int(rate / 70)
    if len(samples) < frame * 3:
        return None
    peak = float(np.max(np.abs(samples))) or 1.0
    pitches = []
    for start in range(0, len(samples) - frame, hop):
        part = samples[start:start + frame].astype("float64")
        part -= part.mean()
        energy = float(part @ part)
        if energy < (0.04 * peak) ** 2 * frame * 0.25:
            continue
        spectrum = np.fft.rfft(part, 2 * frame)
        corr = np.fft.irfft(spectrum * np.conj(spectrum))[:hi + 1]
        if corr[0] <= 0:
            continue
        window = corr[lo:hi + 1] / corr[0]
        lag = int(np.argmax(window)) + lo
        if window[lag - lo] >= 0.45:
            pitches.append(rate / lag)
    if len(pitches) < MIN_VOICED_FRAMES:
        return None
    return float(median(pitches))


def classify(f0):
    if f0 is None:
        return ""
    if f0 < MALE_MAX_HZ:
        return "male"
    return "child" if f0 >= CHILD_MIN_HZ else "female"


def detect_speakers(wav_path, cues):
    """Return one of '', 'male', 'female', 'child' for every cue. Empty means keep the default voice."""
    np = _numpy()
    if np is None:
        return [""] * len(cues)
    try:
        with wave.open(str(wav_path), "rb") as source:
            rate, channels = source.getframerate(), source.getnchannels()
            data = np.frombuffer(source.readframes(source.getnframes()), dtype="<i2")
    except (OSError, wave.Error, EOFError):
        return [""] * len(cues)
    if channels > 1:
        data = data[::channels]
    labels = []
    for cue in cues:
        part = data[max(0, int(cue.start * rate / 1000)):int(cue.end * rate / 1000)]
        labels.append(classify(estimate_f0(part, rate, np)))
    # A single spurious reading in a long scene should not flip the voice: smooth lone outliers.
    for i in range(1, len(labels) - 1):
        if labels[i] and labels[i - 1] == labels[i + 1] and labels[i] != labels[i - 1] and labels[i - 1]:
            labels[i] = labels[i - 1]
    return labels
