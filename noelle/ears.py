"""Hears "Hey Noelle" or "Noelle" (or the hotkey) and turns what follows into text. All of it happens on this PC."""
import collections
import ctypes
import json
import queue
import re
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

import numpy as np
import sounddevice as sd

import echo

HOTKEY_LETTER = "J"   # held together with Ctrl+Alt
WAKE_WORD = True      # False = the microphone is only on while the hotkey is held
GPU_MODEL, CPU_MODEL = "small.en", "base.en"  # the bigger one is too slow without an NVIDIA GPU
WAKE_MODEL = "base.en"

RATE = 16000
BLOCK = RATE // 10            # the microphone delivers 0.1 s at a time
WAKE_WINDOW = 24              # look for "Hey Noelle" in the last 2.4 s
CHECK_EVERY = 5               # at most every 0.5 s, and only while someone is talking
PAUSE = 3                     # 0.3 s of silence starts a new sentence
END_SILENCE = 8               # 0.8 s of silence ends a request
ANSWER_WAIT = 70  # how long to wait for an answer to a question, in tenths of a second
MHM_SILENCE = 9               # about 1 s of silence after just "Hey Noelle" gets an "Mhm"
MAX_REQUEST, WAIT_FOR_REQUEST = 100, 60  # 10 s at most; give up after 6 s without a request

# For a name the quick speech model often misses: words it should expect. What it then hears is checked by the better model.
EXPECT = "Hey Noelle. Noelle, overclock. Noelle, play a song."  # it hears "No well" otherwise

# Ways the speech engine spells "Hey Noelle".
WAKE = re.compile(r"\b(?:hey|hay|hei|hey,? hey)[\s,.!-]+(?:(?:noel(?:le?)?|no[ëe]lle?|nowell|no[ -]elle?)(?:['’]s(?=\W+(?:over|play\b|stop\b|pause\b|skip\b|next\b)))?)\b[\s,.!?:;-]*", re.I)

# Just "Noelle" works too, but only as the first word after a pause, and not when someone is talking about a Noelle.
# "Noelle, six minute timer" can sound like "Noelle's six minute timer".
NAME = re.compile(r"^\W*(?:(?:okay|ok|yo|um+|uh+)\W+)?(?:(?:noel(?:le?)?|no[ëe]lle?|nowell|no[ -]elle?)(?:['’]s(?=\W+(?:over|play\b|stop\b|pause\b|skip\b|next\b)))?)\b(?:['’]s(?=.{1,40}\btimer\b)|(?!['’]))[\s,.!?:;-]*", re.I)
ABOUT_HER = re.compile(r"(?:is|isn't|was|wasn't|has|hasn't|had|does|doesn't|did|didn't|said|says|told|thinks|thought|"
                       r"wants|wanted|likes|liked|loves|went|goes|got|gets|came|comes|made|makes|knows|knew|looks|"
                       r"and|or|but|from|with|just|also|really|always|never|here|will|won't|would|gallagher|coward|"
                       r"(?:can|can't|could|should|might|must) (?!you\b|i\b|we\b))\b", re.I)

# The app's own "Mhm", which the microphone hears too.
MHM = re.compile(r"^(?:(?:m+[\s-]*h+[um]*m+|m{2,}|h+m+|u[hm]+[\s-]*hu[hm]+)\b[\s,.!?-]*)+", re.I)

# While she's talking, her name counts anywhere in what the microphone hears, because her own voice is in there too.
CUT_IN = re.compile(r"\b(?:(?:noel(?:le?)?|no[ëe]lle?|nowell|no[ -]elle?)(?:['’]s(?=\W+(?:over|play\b|stop\b|pause\b|skip\b|next\b)))?)\b(?!['’])[\s,.!?:;-]*", re.I)
BE_QUIET = re.compile(r"(?:(?:okay|ok|all right|alright|and|oh|uh|um|just|please|no)[\s,.…]+)*(?:stop|stop it|stop talking|shut up|shush|hush|quiet|be quiet|never ?mind|enough|"
                      r"that's enough|that's all|cancel|forget it|okay|ok|thanks|thank you|got it)(?: (?:please|now|thanks|thank you))?", re.I)
STOP_WORDS = re.compile(r"(?:^\s*|[.!?,…-]\s*)(?:okay,? |ok,? )?(stop|stop talking|shut up|be quiet|never ?mind|that's enough)[\s.!]*$", re.I)

user32 = ctypes.windll.user32


def after_wake_word(text):
    """What was said after the last "Hey Noelle" or a first word "Noelle", or None if neither was said."""
    found = list(WAKE.finditer(text))
    if found:
        return MHM.sub("", text[found[-1].end():].strip())
    name = NAME.match(text)
    if not name or ABOUT_HER.match(text[name.end():]):
        return None
    return MHM.sub("", text[name.end():].strip())


def load_nvidia_libraries():
    """Load the NVIDIA library that pip installed. The speech engine doesn't find it through PATH."""
    folder = Path(sys.prefix) / "Lib/site-packages/nvidia/cublas/bin"
    for name in ("cublasLt64_12.dll", "cublas64_12.dll"):
        if (folder / name).exists():
            ctypes.WinDLL(str(folder / name), winmode=0)


class Ears:
    def __init__(self, data_folder, models=None):
        """models are the engines when they are already loaded, after an update."""
        from faster_whisper.vad import get_vad_model
        self.data_folder = data_folder
        if models:
            self.model, self.wake_model = models
        else:
            self._load_models()
        self.always = lambda: None  # the same, but also while someone is talking
        self.leave = lambda: None  # may raise something to stop waiting for her name
        self.voice_detector = get_vad_model()
        self.sound = queue.Queue()
        self.stream = None
        self.on_sound = lambda block: None  # told about all sound from the microphone
        self.also_listen_for = lambda: ""  # more words to expect
        self.echo, self.last_at = echo.Echo(), 0.0

    def _load_models(self):
        try:
            load_nvidia_libraries()
            self.model = self._load(GPU_MODEL, "cuda", "int8_float16")
            self.wake_model = self._load(WAKE_MODEL, "cuda", "int8_float16")
            print("Speech recognition is running on the GPU.")
        except (OSError, RuntimeError, ValueError):  # no NVIDIA GPU, or its libraries are missing
            self.model = self.wake_model = self._load(CPU_MODEL, "cpu", "int8")
            print("Speech recognition is running on the CPU.")

    def close(self):
        """Let go of the microphone and the hotkey."""
        self.on_sound = lambda block: None
        self.close_microphone()
        user32.UnregisterHotKey(None, 1)

    def _load(self, name, device, compute_type):
        import ctranslate2
        from faster_whisper import WhisperModel, download_model
        if device == "cuda" and not ctranslate2.get_cuda_device_count():
            raise RuntimeError("no NVIDIA GPU")
        folder = self.data_folder / f"whisper-{name}"
        if not (folder / "model.bin").exists():
            print(f"Downloading the speech model {name} (first time only)...")
            download_model(name, output_dir=str(folder))
        model = WhisperModel(str(folder), device=device, compute_type=compute_type)
        # Missing GPU libraries only show up on first use, and the first use is slow, so do it now.
        list(model.transcribe(np.zeros(RATE, np.float32), language="en")[0])
        return model

    # ---- microphone ----

    def open_microphone(self):
        self.close_microphone()
        self.stream = sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=BLOCK,
                                     callback=self._heard)
        self.stream.start()

    def look_for_microphones(self):
        """Notice a microphone that was connected after she started. Without this, only the ones from then are known."""
        self.close_microphone()
        try:
            sd.stop()
            sd._terminate()
        finally:
            sd._initialize()

    def _heard(self, data, *_):
        block = data[:, 0].copy()
        self.last_at = time.perf_counter()
        self.sound.put(block)
        self.on_sound(block)

    def close_microphone(self):
        if self.stream:
            self.stream.close()
            self.stream = None

    def forget(self):
        """Drop sound that arrived while the app was busy, such as its own voice."""
        while not self.sound.empty():
            self.sound.get_nowait()

    def _next_block(self):
        try:
            return self.sound.get(timeout=3)
        except queue.Empty:
            raise sd.PortAudioError("the microphone stopped sending sound") from None

    # ---- listening ----

    def register_hotkey(self):
        # Ctrl + Alt, without repeats while held
        return bool(user32.RegisterHotKey(None, 1, 0x0001 | 0x0002 | 0x4000, ord(HOTKEY_LETTER)))

    @staticmethod
    def hotkey_pressed():
        message, pressed = wintypes.MSG(), False
        while user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
            pressed = pressed or message.message == 0x0312  # WM_HOTKEY
        return pressed

    def watch(self, saying, played, cut_in):
        """Listen in the background while she says something. Calls cut_in() once if you interrupt her."""
        if WAKE_WORD and self.stream:
            self.forget()
            return Watch(self, saying, played, cut_in)
        return None

    def rest_of(self, watch, on_wake, on_silence):
        """After an interruption, get the request that goes with it. Returns None if you only wanted her to be quiet."""
        if watch.only_quiet:
            return None
        on_wake()
        request = self._until_quiet(watch.blocks, on_silence, after_name)
        return None if BE_QUIET.fullmatch((request or "").strip(" .!,?")) else request or ""

    def next_request(self, on_wake, on_silence, keep=False):
        """Wait for her name or the hotkey. Calls on_wake() at once, then returns the request as text.

        If only "Hey Noelle" was said, calls on_silence(), which says "Mhm".

        Returns "" if nothing was asked, or None if it was a false alarm. keep also listens to what was said just before."""
        if not WAKE_WORD:
            while not self.hotkey_pressed():
                self.always()
                self.leave()
                time.sleep(0.02)
            self.open_microphone()
            try:
                return self._while_held(on_wake)
            finally:
                self.close_microphone()
                self.forget()

        if not self.stream:
            self.open_microphone()
        if not keep:
            self.forget()
        recent = collections.deque(maxlen=WAKE_WINDOW)
        since_check, was_talking, pause, spoken, lead_in = 0, False, WAKE_WINDOW, 0, 0
        while True:
            recent.append(self._next_block())
            self.always()
            if len(recent) < 6 or not self._is_speech(recent):  # not in the middle of a sentence
                self.leave()
            if self.hotkey_pressed():
                return self._while_held(on_wake)
            since_check += 1
            talking = self._is_speech(recent)
            just_stopped, was_talking = was_talking and not talking, talking
            if talking and pause >= PAUSE:
                spoken, lead_in = 0, pause  # a new sentence, and the quiet before it
            pause = 0 if talking else pause + 1
            spoken += 1
            if just_stopped or (talking and since_check >= CHECK_EVERY and len(recent) >= 8):
                since_check = 0
                blocks = list(recent)
                text = self._quick_text(np.concatenate(blocks), EXPECT)
                if not WAKE.search(text):
                    # Just "Noelle" has to be the first word after a pause, so look at this sentence alone.
                    if spoken + PAUSE > WAKE_WINDOW:
                        continue  # it started too long ago
                    if spoken + lead_in < len(blocks):
                        blocks = blocks[-(spoken + lead_in):]
                        text = self._quick_text(np.concatenate(blocks), EXPECT)
                    request = after_wake_word(text)
                    if request is None:
                        continue
                    if not request and talking:
                        since_check = CHECK_EVERY - 2  # look again in a moment, to see what follows her name
                        continue
                if not self._sure(np.concatenate(blocks)):
                    continue
                on_wake()
                return self._until_quiet(blocks, on_silence)

    def next_answer(self, expect="The album. The song."):
        """Listen for a short answer to a question, without "Hey Noelle". Returns "" if nothing is said."""
        was_open = bool(self.stream)
        if not was_open:
            self.open_microphone()
        self.forget()
        blocks, spoke, quiet = [], False, 0
        try:
            while len(blocks) < (100 if spoke else ANSWER_WAIT):
                blocks.append(self._next_block())
                talking = len(blocks) >= 3 and self._is_speech(blocks[-5:])
                spoke = spoke or talking
                quiet = 0 if talking else quiet + 1
                if spoke and quiet >= END_SILENCE:
                    break
            return self.transcribe(np.concatenate(blocks), expect) if spoke else ""
        finally:
            if not was_open:
                self.close_microphone()

    def held_request(self, on_wake):
        """The request spoken while the hotkey is held, right after it was pressed."""
        if not self.stream:
            self.open_microphone()
        self.forget()
        try:
            return self._while_held(on_wake)
        finally:
            if not WAKE_WORD:
                self.close_microphone()

    def _while_held(self, on_wake):
        on_wake()
        blocks = []
        while user32.GetAsyncKeyState(ord(HOTKEY_LETTER)) & 0x8000 and len(blocks) < 300:
            blocks.append(self._next_block())
        if len(blocks) < 4:
            return ""
        blocks.append(self._next_block())  # keep the end of the last word
        text = self.transcribe(np.concatenate(blocks))
        return after_wake_word(text) or text

    def _until_quiet(self, blocks, on_silence, understand=after_wake_word):
        start, quiet, loudest, prompted = len(blocks), 0, 0.0, False
        while True:
            blocks.append(self._next_block())
            loudness = float(np.sqrt(np.mean(np.concatenate(blocks[-3:]) ** 2)))
            speech = self._is_speech(blocks[-5:])
            if speech:  # not the app's own listening sound, which can be louder than you
                loudest = max(loudest, loudness)
            # Singing in the background is speech too, but it's much quieter than you once the music is dimmed.
            talking = speech and loudness > loudest * 0.2
            quiet = 0 if talking else quiet + 1
            waited = len(blocks) - start
            if quiet == END_SILENCE or waited >= MAX_REQUEST:
                request = understand(self.transcribe(np.concatenate(blocks)))
                if (request and prompted and waited < 20 and " " not in request
                        and request[0].lower() in "mhuao"):
                    request = ""  # its own "Mhm", misheard as a word like "Mum"
                if request or request is None or waited >= MAX_REQUEST:
                    return request
            elif quiet == MHM_SILENCE and not prompted:
                prompted = True
                on_silence()
                start, quiet = len(blocks), 0
            elif quiet > END_SILENCE and waited >= WAIT_FOR_REQUEST:
                return ""

    def _is_speech(self, blocks):
        sound = np.concatenate(list(blocks)[-5:])
        sound = sound[-(len(sound) // 512 * 512):]
        return float(self.voice_detector(sound).ravel()[-6:].max()) > 0.5

    def _sure(self, sound):
        """Ask the better model whether her name was really said, when the quick one was told to expect it."""
        return not EXPECT or after_wake_word(self._quick_text(sound, EXPECT, self.model)) is not None

    def _quick_text(self, sound, expect=None, model=None):
        segments, _ = (model or self.wake_model).transcribe(sound, initial_prompt=expect, language="en", beam_size=1, temperature=0.0,
                                                 without_timestamps=True, max_new_tokens=24,
                                                 condition_on_previous_text=False)
        return " ".join(s.text for s in segments)

    def transcribe(self, sound, prompt=None):
        prompt = prompt or "Hey Noelle. Noelle, overclock. Noelle, play a song by an artist on Spotify." + self.also_listen_for()
        segments, _ = self.model.transcribe(sound, language="en", beam_size=3, vad_filter=True,
                                            initial_prompt=prompt)
        return " ".join(s.text.strip() for s in segments).strip()


def after_name(text):
    """What was said after the last time her name came up, or None."""
    found = list(CUT_IN.finditer(text)) or list(WAKE.finditer(text))
    return MHM.sub("", text[found[-1].end():].strip()) if found else None


class Watch:
    """Listens for "Noelle", or "stop", while she is talking. played() tells what she has said so far."""
    KEEP = 150  # how much sound to compare with her voice, in tenths of a second

    def __init__(self, ears, saying, played, cut_in):
        self.ears, self.played, self.cut_in = ears, played, cut_in
        self.says_name, self.says_stop = bool(CUT_IN.search(saying)), bool(re.search(r"\b(?:stop|quiet|mind|enough)", saying, re.I))
        self.blocks, self.heard, self.only_quiet, self.done = [], False, False, False
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _understand(self, text):
        """Returns "name", "quiet" or None."""
        if WAKE.search(text) or not self.says_name and CUT_IN.search(text):
            return "name"
        return "quiet" if not self.says_stop and STOP_WORDS.search(text) else None

    def _without_her(self, blocks, began, finished=False):
        """The sound without her own voice. began is the time of the first block."""
        heard = np.concatenate(blocks)
        played = []
        for when, sound, rate in list(self.played()):
            at = int((when - began) * RATE)
            sound = echo.resample(sound[:int((len(heard) - at) / RATE * rate)], rate) if at < len(heard) else sound[:0]
            if at < 0:
                sound, at = sound[-at:], 0
            if len(sound):
                played.append((sound, at))
        return self.ears.echo.clean(heard, played, finished)

    def _run(self):
        blocks, since, count, begins = [], 0, 0, collections.deque(maxlen=50)
        try:
            while not self.done:
                try:
                    blocks.append(self.ears.sound.get(timeout=0.2))
                except queue.Empty:
                    continue
                count += 1
                # When the very first block began, as well as can be told from when the blocks arrive
                begins.append(self.ears.last_at - (self.ears.sound.qsize() + count) * BLOCK / RATE)
                blocks, since = blocks[-self.KEEP:], since + 1
                if since < 3 or len(blocks) < 6 or self.ears.sound.qsize() > 3:
                    continue
                since = 0
                began = float(np.median(begins)) + (count - len(blocks)) * BLOCK / RATE
                clean = self._without_her(blocks, began)[-WAKE_WINDOW * BLOCK:]
                recent = list(clean.reshape(-1, BLOCK))
                if not self.ears._is_speech(recent):
                    continue
                found = self._understand(self.ears._quick_text(clean))
                if EXPECT and not found and not self.says_name and CUT_IN.search(self.ears._quick_text(clean, EXPECT)):
                    found = "name" if CUT_IN.search(self.ears._quick_text(clean, EXPECT, self.ears.model)) else None
                if found and not self.done:
                    self.blocks, self.heard, self.only_quiet = recent, True, found == "quiet"
                    self.cut_in()
                    return
            if len(blocks) > 20:  # learn how she sounds in this room
                self._without_her(blocks, float(np.median(begins)) + (count - len(blocks)) * BLOCK / RATE, finished=True)
        except Exception as error:  # she can finish what she's saying, whatever goes wrong here
            print(f"   Couldn't listen while talking: {type(error).__name__}: {error}")

    def stop(self):
        self.done = True
        self.thread.join(3)


class MusicDimmer:
    """Turns Spotify and audiobooks down on this PC while you speak, so the app can hear you over them, and eases them back up."""
    PLAYERS = ("spotify.exe", "nutty audiobooks.exe")
    LOW = 0.15  # how loud they stay, compared with before
    DOWN, UP = 0.2, 1.3  # seconds the change takes
    HOLD = 0.7  # seconds to stay low first, in case she is about to answer

    def __init__(self, data_folder):
        self.note = data_folder / "dimmed.txt"  # lets the next start undo it if the app is closed mid-request
        self.lock, self.turn, self.fading = threading.Lock(), 0, None
        try:
            if self.note.exists():
                self._move(self.turn, 1, 0, 0)
        except (OSError, ValueError) as error:
            print(f"   Couldn't turn the music back up: {error}")

    @classmethod
    def _players(cls):
        """The players that are open, as (name, volume, whether it is making sound)."""
        from pycaw.pycaw import AudioUtilities
        found = []
        for session in AudioUtilities.GetAllSessions():
            name = session.Process.name().lower() if session.Process else ""
            if name == "msedgewebview2.exe" and cls._is_youtube(session.Process):
                name = "youtube music"
            elif name not in cls.PLAYERS:
                continue
            found.append((name, session.SimpleAudioVolume, session.State == 1))
        return found

    @staticmethod
    def _is_youtube(process):
        """Whether it belongs to the YouTube Music window. Other apps play sound through the same Windows part."""
        import psutil
        try:
            return any("youtube_player.py" in part for parent in process.parents() for part in parent.cmdline())
        except psutil.Error:
            return False

    def _move(self, turn, share, seconds, wait):
        """Bring the players to a share of their own volume, smoothly, unless a newer request takes over."""
        until = time.monotonic() + wait
        while time.monotonic() < until:
            if turn != self.turn:
                return
            time.sleep(0.02)
        players = self._players()
        with self.lock:
            if turn != self.turn:
                return
            levels = json.loads(self.note.read_text()) if self.note.exists() else {}
            if not isinstance(levels, dict):  # written by an older version
                levels = {"spotify.exe": levels}
            if share < 1:
                for name, volume, active in players:
                    if active:  # Spotify turns itself down while it's paused, so that says nothing
                        levels.setdefault(name, volume.GetMasterVolume())
                self.note.write_text(json.dumps(levels))
        moves = [(volume, volume.GetMasterVolume(), levels[name] * share) for name, volume, _ in players if name in levels]
        started = time.monotonic()
        while True:
            done = min(1, (time.monotonic() - started) / seconds) if seconds else 1
            eased = done * done * (3 - 2 * done)
            with self.lock:
                if turn != self.turn:
                    return
                for volume, before, after in moves:
                    volume.SetMasterVolume(before + (after - before) * eased, None)
            if done == 1:
                break
            time.sleep(0.015)
        if share < 1:
            self._keep_low(turn, share, levels)
        else:
            self._finish(turn, levels)

    def _keep_low(self, turn, share, levels):
        """Also turn down music that starts while she is listening or talking."""
        until = time.monotonic() + 120
        while time.monotonic() < until:
            players = self._players()
            with self.lock:
                if turn != self.turn:
                    return
                before = dict(levels)
                for name, volume, active in players:
                    now = volume.GetMasterVolume()
                    if active and (name not in levels or now > levels[name] * share + 0.01):
                        levels[name] = max(levels.get(name, 0), now)  # it may still be fading in by itself
                        volume.SetMasterVolume(levels[name] * share, None)
                if levels != before:
                    self.note.write_text(json.dumps(levels))
            time.sleep(0.03)

    def _finish(self, turn, levels):
        """Once everything is back up, look for a player that restarted in the meantime and is still low."""
        players = self._players()
        with self.lock:
            if turn != self.turn:
                return
            for name, volume, active in players:
                if active and name in levels and volume.GetMasterVolume() < levels[name] - 0.01:
                    volume.SetMasterVolume(levels[name], None)
            self.note.unlink(missing_ok=True)

    def _start(self, *how):
        with self.lock:
            self.turn += 1
            turn = self.turn

        def work():
            import comtypes
            comtypes.CoInitialize()
            try:
                self._move(turn, *how)
            except (OSError, ValueError) as error:
                print(f"   Couldn't change the music volume: {error}")
        self.fading = threading.Thread(target=work, daemon=True)
        self.fading.start()

    def dim(self):
        self._start(self.LOW, self.DOWN, 0)

    def restore(self):
        if self.note.exists() or self.fading and self.fading.is_alive():
            self._start(1, self.UP, self.HOLD)
