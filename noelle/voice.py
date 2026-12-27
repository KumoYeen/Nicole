"""Speaks replies with Kokoro, on this PC. Falls back to the Windows voice if Kokoro isn't there."""
import os
import random
import re
import threading
import time
import wave
from pathlib import Path

import numpy as np
import sounddevice as sd

import tone

VOICE = "af_heart"  # others: af_bella, am_michael, am_fenrir, bf_emma, bm_george
MIX = {"af_sarah": 0.25, "af_jessica": 0.25}  # other voices to mix in, with how much of each: {"af_sarah": 0.25}
SPEED = 1.0
SOUNDS = Path(__file__).parent / "sounds"  # listening.wav plays when she wakes up; delete it for silence
PRONUNCIATIONS = Path(os.environ.get("HEY_CLAUDE_FROM") or Path(__file__).parent) / "Pronunciations.txt"  # names she would get wrong
KNOWN = {"noelle": "/noʊˈɛl/", "as read": "/æz ɹˈɛd/",
         "jotaro": "/ʤˈoʊtəɹˌoʊ/", "josuke": "/ʤˈoʊskeɪ/", "giorno": "/ʤˈɔɹnoʊ/", "jolyne": "/ʤoʊlˈin/"}  # said like "no L"; Pronunciations.txt can change it
MHM = "mhˈʌm."  # as sounds, because Kokoro spells out the letters of "Mhm"



class Interrupted(Exception):
    """You started talking while she was."""


PAUSE = 5  # how long a comma or full stop lasts, counted in sounds


class Voice:
    def __init__(self, data_folder, kokoro=None):
        """kokoro is an engine that is already loaded, after an update."""
        listening = SOUNDS / "listening.wav"
        self.listening_sound = read_wav(listening) if listening.exists() else None
        interrupted = SOUNDS / "interrupted.wav"  # plays when you cut her off
        self.interrupted_sound = read_wav(interrupted) if interrupted.exists() else self.listening_sound
        ring = SOUNDS / "timer.wav"
        self.ring_sound = read_wav(ring) if ring.exists() else self.listening_sound
        self.played = []  # (when, sound, rate) of what she is saying now, to tell it from your voice
        model, voices = data_folder / "kokoro/kokoro-v1.0.onnx", data_folder / "kokoro/voices-v1.0.bin"
        self.kokoro = self.windows = None
        self.chime_ends = 0.0
        self.hushed, self.playing, self.rate, self.started = False, None, 24000, 0.0
        self.listen_for_key = lambda: False  # whether the hotkey was pressed
        try:
            from kokoro_onnx import Kokoro
            self.kokoro = kokoro or Kokoro(str(model), str(voices))
            self.style = VOICE
            if MIX:
                parts = {VOICE: 1 - sum(MIX.values()), **MIX}
                self.style = sum(self.kokoro.get_voice_style(name) * part for name, part in parts.items()).astype(np.float32)
            # Made ahead, so it plays at once.
            self.short_sounds = [self.kokoro.create(MHM, voice=self.style, speed=SPEED, lang="en-us", is_phonemes=True)]
            # "Uh-huh?" and "Mhm?" in Heart's voice, shaped by hand to rise like a question.
            recorded = [file for file in (SOUNDS / "mhm.wav", SOUNDS / "uhhuh.wav") if file.exists()]
            if VOICE == "af_heart" and recorded:
                self.short_sounds = [read_wav(file) for file in recorded]
        except Exception as error:  # whatever is wrong with it, a plain voice is better than none
            print(f"Using the Windows voice, because Kokoro didn't load: {error}")
            self.kokoro = None
            import comtypes.client
            self.windows = comtypes.client.CreateObject("SAPI.SpVoice")

    def _make(self, text):
        sound, rate = self._read(text)
        return (tone.rise(sound, rate) if tone.goes_up(text) else sound), rate

    def _read(self, text):
        names = own_sounds()
        if names and re.search(names_in(names), text, re.I):
            return self.kokoro.create(self._with_names(text, names), voice=self.style, speed=SPEED, lang="en-us", is_phonemes=True)
        return self.kokoro.create(text, voice=self.style, speed=SPEED, lang="en-gb" if VOICE[0] == "b" else "en-us")

    def _with_names(self, text, names):
        """The sounds of a text, with the names from Pronunciations.txt said your way."""
        language, said, at = "en-gb" if VOICE[0] == "b" else "en-us", "", 0

        def rest(part):
            if not re.search(r"\w", part):
                return part
            space = " " if part[0].isspace() else "", " " if part[-1].isspace() else ""
            return space[0] + self.phonemize(part.strip(), language).strip() + space[1]

        for found in re.finditer(names_in(names), text, re.I):
            sound = names[found[1].lower()]
            sound = sound.strip("/") if sound.startswith("/") else self.phonemize(sound, language).strip()
            ending = ("s" if sound[-1] in "ptkfθ" else "ɪz" if sound[-1] in "szʃʒ" else "z") if found[2] else ""
            said, at = said + rest(text[at:found.start()]) + sound + ending, found.end()
        return said + rest(text[at:])

    def sounds_of(self, text):
        """The sounds of a name in English, or your own way if it's in Pronunciations.txt."""
        names = own_sounds()
        return self._with_names(text, names) if re.search(names_in(names), text, re.I) else self.phonemize(text, "en-us")

    def _play(self, sound, rate):
        if self.hushed:
            raise Interrupted
        self.playing, self.rate = np.array(sound, np.float32), rate
        self.started = time.perf_counter()
        sd.play(self.playing, rate)
        self.played.append((self.started + sd.get_stream().latency, self.playing, rate))

    def _wait(self):
        """Wait until she has finished. Raises Interrupted if hush() was called."""
        while True:
            if self.listen_for_key():
                self.hush()
            if self.hushed:
                raise Interrupted
            try:
                playing = sd.get_stream().active
            except RuntimeError:  # nothing has been played yet
                playing = False
            if not playing and time.perf_counter() >= self.chime_ends:
                return
            time.sleep(0.01)

    def ring(self):
        """Play the sound of a timer. It can be interrupted, just like when she talks."""
        self._wait()
        if self.ring_sound:
            try:
                self._play(*self.ring_sound)
            except sd.PortAudioError as error:
                print(f"   Couldn't ring: {error}")

    def wait(self, seconds):
        """Wait until so long after the last sound began. Raises Interrupted if you cut in."""
        until = max(self.started, time.perf_counter() - seconds) + seconds
        self._wait()
        while time.perf_counter() < until:
            self._wait()
            time.sleep(0.02)

    def hush(self):
        """Stop talking at once, without a click. Can be called from anywhere."""
        self.hushed = True
        if self.playing is not None:
            now = int((time.perf_counter() - self.started + 0.03) * self.rate)
            fade = self.playing[now:now + self.rate // 12]  # the player reads from this same memory
            fade *= np.linspace(1, 0, len(fade), dtype=np.float32)
            self.playing[now + len(fade):] = 0

    def ready(self):
        """Allow her to talk again after hush()."""
        self.hushed, self.playing, self.played = False, None, []

    def chime(self, interrupted=False):
        """Play the sound that means she's listening, without waiting for it to finish.

        It has a stream of its own, because sd.play cuts off what is still playing, such as when she says "Mhm?"."""
        sound = self.interrupted_sound if interrupted else self.listening_sound
        if sound:
            self.chime_ends = time.perf_counter() + len(sound[0]) / sound[1]
            threading.Thread(target=self._play_whole, args=sound, daemon=True).start()

    def _play_whole(self, sound, rate):
        try:
            with sd.OutputStream(rate, channels=1, dtype="float32") as stream:
                stream.write(sound.reshape(-1, 1))  # leaving the block waits for the last bit
        except sd.PortAudioError as error:
            self.chime_ends = 0.0
            print(f"   Couldn't play the listening sound: {error}")

    def mhm(self):
        """Say "Mhm?" or "Uh-huh?" without waiting for it to finish."""
        if not self.kokoro:
            self.windows.Speak("Mm hmm", 1)  # 1 = don't wait
            return
        try:
            sd.play(*random.choice(self.short_sounds))
        except sd.PortAudioError as error:
            print(f"   Couldn't speak: {error}")

    def phonemize(self, text, language):
        """The sounds of some text, as spoken in a language."""
        import phonemizer
        if self.kokoro:  # Kokoro brings the program that does this
            return phonemizer.phonemize(text, language, preserve_punctuation=True, with_stress=True)
        raise RuntimeError("Kokoro isn't loaded")

    def say_name(self, reading):
        """Say a name slowly, then at normal speed."""
        for speed in (0.65, 0.95):
            sound, rate = self.kokoro.create(reading.phonemes, voice=reading.voice or self.style, speed=speed,
                                             lang="en-us", is_phonemes=True)
            self._wait()
            self._play(sound, rate)
        self._wait()

    def say_playing(self, title, artist, place="spˈɑTəfˌI"):
        """Say "Playing (title) by (artist) on Spotify", or another place, given how the names sound."""
        try:
            sound, rate = self.kokoro.create(f"plˈeɪɪŋ {title} baɪ {artist} ˌɔn {place}.", voice=self.style, speed=SPEED,
                                             lang="en-us", is_phonemes=True)
            self._wait()
            self._play(sound, rate)
            self._wait()
        except (sd.PortAudioError, RuntimeError, ValueError, AttributeError) as error:
            print(f"   Couldn't speak: {error}")

    def say(self, text, follow=None):
        """Say something. follow(word, starts, end) is told when each word of a sentence is spoken, as it begins:
        the number of its first word in text.split(), the time each word starts, and the time the sentence ends."""
        if not self.kokoro:
            self.windows.Speak(text)
            return
        try:
            words, first = [spoken(word) for word in text.split()], 0
            for i, word in enumerate(words, 1):
                if i < len(words) and not re.search(r"[.!?][\"')]*$", word):
                    continue
                sentence, start, first = words[first:i], first, i
                if not re.search(r"\w", " ".join(sentence)):
                    continue
                # Prepare each sentence while the one before it is playing.
                sound, rate = self._make(" ".join(sentence))
                starts, end = self._word_times(sentence, sound, rate) if follow else ([], 0)
                self._wait()
                self._play(sound, rate)
                if follow:
                    now = time.perf_counter() + sd.get_stream().latency
                    follow(start, [now + at for at in starts], now + end)
            self._wait()
        except (sd.PortAudioError, RuntimeError, ValueError) as error:
            print(f"   Couldn't speak: {error}")

    def _word_times(self, words, sound, rate):
        """Estimate when each word starts, in seconds, from how many sounds it has. Kokoro doesn't tell."""
        loud = np.flatnonzero(np.abs(sound) > 0.02)
        begin, end = (loud[0] / rate, loud[-1] / rate) if len(loud) else (0, len(sound) / rate)
        said = self.phonemize([re.sub(r"[^\w'’.+-]", "", word) or "a" for word in words], "en-us")
        lengths = []
        for word, sounds in zip(words, said):
            pause = PAUSE if re.search(r"[,;:.!?)–—]$", word) else 0
            lengths.append(2 + len(re.sub(r"[ˈˌ\s.]", "", sounds)) + pause)
        lengths[-1] -= PAUSE if re.search(r"[,;:.!?)–—]$", words[-1]) else 0  # the silence at the end isn't counted
        before = np.concatenate([[0], np.cumsum(lengths)])
        return list(begin + (end - begin) * before[:-1] / before[-1]), end


def own_sounds():
    """What Pronunciations.txt says, as {name: sound}. It is read every time, so edits count at once."""
    try:
        lines = PRONUNCIATIONS.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        lines = []
    pairs = [line.split("=", 1) for line in lines if "=" in line and not line.lstrip().startswith("#")]
    return KNOWN | {name.strip().lower(): sound.strip() for name, sound in pairs if name.strip() and sound.strip(" /")}


def names_in(names):
    return rf"(?<!\w)({'|'.join(re.escape(n) for n in sorted(names, key=len, reverse=True))})(['’]s)?(?!\w)"


def spoken(word):
    """How to write a word so it's read out right."""
    word = re.sub(r"\b(\d*)d(\d+)\b", r"\1 dee \2", word)  # dice, such as 8d6
    word = re.sub(r"\+(?=\d)", " plus ", word).strip()
    return re.sub(r"^ft\b\.?", "feet", word)


def read_wav(file):
    with wave.open(str(file)) as sound:
        samples = np.frombuffer(sound.readframes(sound.getnframes()), np.int16)
        return samples.astype(np.float32) / 32768, sound.getframerate()
