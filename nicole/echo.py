"""Takes her own voice out of what the microphone hears, so she can hear you while she is talking.

It compares what she played with what came back, works out how the speakers and the room change it, and subtracts that."""
import numpy as np

RATE = 16000
SIZE, HOP = 4096, 1024  # 0.26 s, longer than most of a room's echo
EARLY, LATE = int(0.15 * RATE), int(0.5 * RATE)  # how far off the start of a sound may be
WINDOW = np.hanning(SIZE + 1)[:-1].astype(np.float32)


def resample(sound, rate):
    if rate == RATE:
        return sound
    count = int(len(sound) * RATE / rate)
    size = max(1, round(rate / RATE))
    if size > 1:
        sound = np.convolve(sound, np.ones(size) / size, "same")
    return np.interp(np.arange(count) * rate / RATE, np.arange(len(sound)), sound).astype(np.float32)


def spectra(sound):
    count = 1 + (len(sound) - SIZE) // HOP
    frames = np.lib.stride_tricks.sliding_window_view(sound, SIZE)[::HOP][:count]
    return np.fft.rfft(frames * WINDOW, axis=1)


class Echo:
    def __init__(self):
        self.cross = self.power = None  # how the room answers, kept from one reply to the next
        self.reduced = 0.0  # by how many decibels, last time

    def _lag(self, played, heard, at):
        """How many samples later than expected a sound arrived, or None if it can't be heard."""
        start = max(0, at - EARLY)
        part = heard[start:at + len(played) + LATE]
        played = played[:len(part)]
        if len(part) < RATE // 3 or not np.any(played):
            return None
        size = 1 << int(np.ceil(np.log2(len(part) + len(played))))
        both = np.fft.rfft(part, size) * np.conj(np.fft.rfft(played, size))
        match = np.fft.irfft(both / (np.abs(both) ** 0.6 + 1e-9), size)[:EARLY + LATE]
        best = int(np.argmax(np.abs(match)))
        if np.abs(match[best]) < 6 * np.sqrt(np.mean(match ** 2)):
            return None
        return start + best - at

    def clean(self, heard, played, finished=False):
        """heard is everything since she began. played has (sound at 16 kHz, expected start in samples) for each sentence."""
        if len(heard) < SIZE:
            return heard
        padded = np.concatenate([np.zeros(SIZE, np.float32), heard, np.zeros(SIZE, np.float32)])
        source, usual = np.zeros(len(padded), np.float32), None
        lags = [self._lag(sound, heard, at) for sound, at in played]
        known = [lag for lag in lags if lag is not None]
        if not known:
            return heard
        usual = int(np.median(known))
        for (sound, at), lag in zip(played, lags):
            start = SIZE + at + (usual if lag is None else lag) - 64  # a little early, so the filter only looks back
            begin, end = max(0, start), min(len(padded), start + len(sound))
            if end > begin:
                source[begin:end] += sound[begin - start:end - start]
        x, y = spectra(source), spectra(padded)
        cross, power = np.sum(np.conj(x) * y, axis=0), np.sum(np.abs(x) ** 2, axis=0)
        if self.power is not None:  # what earlier replies taught counts less and less
            share = min(1.0, 0.5 * np.sum(power) / np.sum(self.power) + 0.1)
            cross, power = cross + share * self.cross, power + share * self.power
        room = cross / (power + 1e-3 * np.mean(power) + 1e-9)
        echo = x * room
        left = y - echo
        # What is still left of her voice is quieter than what was taken out, so turn those parts down as well.
        remains = np.abs(echo) ** 2 * 0.25
        left *= np.maximum(0.08, 1 - remains / (np.abs(left) ** 2 + 1e-9))
        frames = np.fft.irfft(left, SIZE, axis=1) * WINDOW
        out, weight = np.zeros(len(padded)), np.full(len(padded), 1e-6)
        for i, frame in enumerate(frames):
            out[i * HOP:i * HOP + SIZE] += frame
            weight[i * HOP:i * HOP + SIZE] += WINDOW ** 2
        if finished:
            self.cross, self.power = cross, power
        result = (out / weight)[SIZE:SIZE + len(heard)].astype(np.float32)
        self.reduced = 10 * np.log10((np.mean(heard ** 2) + 1e-12) / (np.mean(result ** 2) + 1e-12))
        return result
