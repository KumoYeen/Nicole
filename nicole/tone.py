"""Makes a question go up at the end. Kokoro reads "Should I play it?" almost like "I should play it"."""
import re

import numpy as np

TOP = 1.5       # how high it ends, compared with the rest of the sentence
RISE = 0.42     # how many seconds before the end it starts to go up
LOW, HIGH = 65, 450  # the pitches a voice like hers can have
STEP = 0.005

# These go down at the end in normal speech too: "What do you want?", "The album, or the song?"
FALLS = re.compile(r"^\W*(?:(?:so|and|but|well|sorry|okay|oh|hey|hmm|um)\W+)*(?:what|which|who|whom|whose|when|where|why|how)\b|\bor\b", re.I)


def goes_up(sentence):
    """Whether a sentence is a question that you answer with yes or no."""
    return bool(re.search(r"\?[\"'”’)]*$", sentence.strip())) and not FALLS.search(sentence)


def pitches(sound, rate):
    """The pitch every STEP seconds, 0 where there is none, such as in an "s"."""
    size, found = int(rate * 0.045), []
    loud = np.abs(sound).max() * 0.06
    shape = np.hanning(size)
    fades = np.correlate(shape, shape, "full")[size - 1:]
    fades = fades / fades[0]
    for at in range(0, len(sound) - size, int(rate * STEP)):
        piece = sound[at:at + size]
        if np.abs(piece).max() < loud:
            found.append(0)
            continue
        alike = np.correlate(piece * shape, piece * shape, "full")[size - 1:]
        alike = alike / np.maximum(fades, 0.05)  # the further apart, the less of the piece is compared
        part = alike[int(rate / HIGH):int(rate / LOW)]
        peaks = np.flatnonzero((part[1:-1] >= part[:-2]) & (part[1:-1] >= part[2:])) + 1
        peaks = peaks[part[peaks] > 0.35 * alike[0]] if len(peaks) else peaks
        # Two vibrations look as much alike as one, so take the first that is nearly the best.
        found.append(rate / (int(rate / HIGH) + peaks[part[peaks] > 0.85 * part[peaks].max()][0]) if len(peaks) else 0)
    return np.array(found, float)


def rise(sound, rate):
    """The same sound with its last part going up. It stays just as long."""
    sound = np.array(sound, np.float32)
    pitch = pitches(sound, rate)
    voiced = np.flatnonzero(pitch)
    if len(voiced) < 12:
        return sound
    normal = float(np.median(pitch[voiced]))
    hop, middle = int(rate * STEP), int(rate * 0.0225)
    loud = np.array([np.abs(sound[at * hop:at * hop + 2 * middle]).max() for at in voiced])
    last = voiced[np.flatnonzero(loud > 0.2 * loud.max())[-1]]  # not the breath after it
    first = max(last - int(RISE / STEP), voiced[0])
    # Her voice can get gravelly at the end. That has no clear pitch, but it hums rather than hisses, so it goes up too.
    known, rough = voiced[pitch[voiced] > 0.55 * normal], []
    for at in range(first, last + 1):
        piece = sound[at * hop:at * hop + 2 * middle]
        hisses = np.mean(np.diff(np.signbit(piece)) != 0) * rate / 2 > 2200
        if pitch[at] <= 0.55 * normal and np.abs(piece).max() > 0.1 * loud.max() and not hisses:
            rough.append(at)
    if len(known) > 1 and rough:
        pitch[rough] = np.interp(rough, known, pitch[known])
        voiced = np.flatnonzero(pitch)
    result = sound.copy()
    # Each stretch with a pitch is taken apart into single vibrations, which are put back closer together.
    stretches = np.split(voiced, np.flatnonzero(np.diff(voiced) > 3) + 1)
    for stretch in stretches:
        stretch = stretch[stretch >= first]
        if len(stretch) < 4:
            continue
        own = pitch[stretch]
        own = np.array([np.median(own[max(0, i - 3):i + 4]) for i in range(len(own))])  # without single mistakes
        begin, end = stretch[0] * hop + middle, stretch[-1] * hop + middle
        places = stretch * hop + middle
        period = lambda at: rate / np.interp(at, places, own)

        def wanted(at):
            part = np.clip((at - (first * hop + middle)) / max((last - first) * hop, 1), 0, 1)
            up = part * part * (3 - 2 * part)
            return rate / (np.interp(at, places, own) * (1 - up) + normal * TOP * up)

        marks, at = [], begin
        while at < end:
            reach = int(period(at) * (0.5 if not marks else 0.2))
            near = sound[max(at - reach, 0):at + reach + 1]
            at = max(at - reach, 0) + int(np.argmax(near))
            if marks and at <= marks[-1]:
                at = marks[-1] + int(period(marks[-1]))
            marks.append(at)
            at += int(period(at))
        if len(marks) < 3:
            continue
        marks = np.array(marks)
        made, weight, at = np.zeros(len(sound), np.float32), np.zeros(len(sound), np.float32), float(marks[0])
        while at <= marks[-1]:
            source = marks[np.abs(marks - at).argmin()]
            half = int(period(source))
            to = int(round(at))
            if source - half >= 0 and source + half < len(sound) and to - half >= 0 and to + half < len(sound):
                window = np.hanning(2 * half + 1).astype(np.float32)
                made[to - half:to + half + 1] += sound[source - half:source + half + 1] * window
                weight[to - half:to + half + 1] += window
            at += wanted(at)
        made /= np.maximum(weight, 1)
        made *= min(1, np.abs(sound[begin:end]).max() / max(np.abs(made).max(), 1e-6))  # not louder than it was
        # Ease from the old sound into the new one, and back.
        ease, mix = int(rate * 0.008), np.zeros(len(sound), np.float32)
        mix[marks[0]:marks[-1]] = 1
        mix = np.clip(np.convolve(mix, np.ones(ease) / ease, "same") * 2 - 1, 0, 1).astype(np.float32)
        result = result * (1 - mix) + made * mix
    return result
