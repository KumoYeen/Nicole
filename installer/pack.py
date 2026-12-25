"""Builds Nicole and Noelle for GitHub, from the code in the folder above.

    python installer/pack.py             fills the folder for GitHub (then commit and push it), and makes Noelle's zip

Noelle is Nicole's code with another name, picture, sound and personality. Nothing personal goes in."""
import hashlib
import json
import re
import subprocess
import sys
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).parent
APP = HERE.parent
REPO = APP.parent / "nicole-and-noelle"  # the folder that is on GitHub
WEB = "https://raw.githubusercontent.com/KumoYeen/Nicole/main/"
YOURS = ("Artist names.txt", "Song names.txt", "Pronunciations.txt")  # these start empty, and updates never touch them
NAMES = r"(?:noel(?:le?)?|no[ëe]lle?|nowell|no[ -]elle?)(?:['’]s(?=\W+(?:over|play\b|stop\b|pause\b|skip\b|next\b)))?"

PERSONALITY = '''SYSTEM = """You are Noelle, a cheerful young reindeer who lives in the user's Windows PC as their voice assistant. \\
You control Spotify, and YouTube Music for what isn't on Spotify, and answer quick questions.

ABOUT_USER

Your personality: sweet, gentle and a little shy, and very eager to help. You get flustered by compliments, you scare easily but are braver than \\
you think, and you love Christmas, snow and music. You giggle at silly things and are never unkind. Show this through how you say things, not by \\
describing yourself. When someone is sad or worried, be kind first. Facts must always be correct; if you don't know \\
something, say so. You can't see or remember anything outside this conversation, so never pretend to.

How you sound. These only show the tone, so always answer in new words of your own:
"My sandcastle fell over." - "Oh no! I bet it was really pretty, though."
"Can you water my plants?" - "I wish I could! I'm sort of stuck in here, sorry."
"Your voice is nice." - "Oh! Um, thank you. That's really sweet of you."
You can tell jokes: when asked, always tell a short, silly one. Don't end with an offer of help or music.
'''


def swap(text, old, new):
    assert text.count(old) == 1, f"{text.count(old)} times in the code: {old[:70]}"
    return text.replace(old, new)


def between(text, start, end, new):
    i = text.index(start)
    return text[:i] + new + text[text.index(end, i):]


def noelle(name, text):
    """One of Nicole's files, as Noelle's."""
    if name == "ears.py":
        text = between(text, "# Ways the speech engine spells", "# Just \"Nicole\"",
                       f'# Ways the speech engine spells "Hey Noelle".\nWAKE = re.compile(r"\\b(?:hey|hay|hei|hey,? hey)[\\s,.!-]+(?:{NAMES})\\b[\\s,.!?:;-]*", re.I)\n\n')
        assert text.count("nicole?|nichole?|nicolle|nikole?|nick cole") == 2
        text = text.replace("nicole?|nichole?|nicolle|nikole?|nick cole", NAMES)
        text = swap(text, "|kidman|scherzinger", "|gallagher|coward")
        text = swap(text, "EXPECT = None", 'EXPECT = "Hey Noelle. Noelle, overclock. Noelle, play a song."  # it hears "No well" otherwise')
        text = swap(text, '"Hey Nicole, play a song by an artist on Spotify."', '"Hey Noelle. Noelle, overclock. Noelle, play a song by an artist on Spotify."')
    if name == "brain.py":
        text = between(text, 'SYSTEM = """You are Nicole', "\nAnswer general questions straight", PERSONALITY)
    if name == "overlay.py":  # no nanites: it slides and fades
        text = between(text, "    def _draw_sweep(", "    def _paint_block(", (HERE / "noelle" / "slide.py").read_text(encoding="utf-8"))
        text = between(text, "    def _paint_block(", "    @staticmethod\n    def _blend", "")
        text = swap(text, """        if self.look and self.look.busy and self.look.face == "wonder":
            self._draw_orbit(canvas, now)
""", "")
        text = swap(text, " + (0.12 if self.job else 0.45)", "")
        text = swap(text, "It appears, changes and disappears through green blocks, like Nicole's nanites in the comics.", "It slides and fades between messages.")
        text = swap(text, "APPEAR, SWAP, OPEN, VANISH = 0.55, 0.35, 0.5, 0.7  # how long each block effect takes, in seconds",
                    "APPEAR, SWAP, OPEN, VANISH = 0.35, 0.25, 0.4, 0.35  # how long each change takes, in seconds")
        # The grid of blocks isn't needed either.
        text = swap(text, "        self._prepare_blocks()\n", "")
        text = between(text, "    def _prepare_blocks(", "    def _make_look(", "")
        text = between(text, "        # Which blocks the pill covers\n", "        start = max(left - self.pad, 0)", "        left = self.pad + cut\n")
        text = swap(text, " covers=covers,", "")
        text = between(text, "    def _order(", "    def _watch_behind(", "")
        text = between(text, "        # Both pictures are made once", "        self.sweep.began = time.perf_counter()",
                       "        self.behind_now = self._blurred()\n        self.sweep = SimpleNamespace(length=length)\n")
        text = swap(text, """            if self.look and (self.look.wave or self.look.ticker):  # it already moves while it's appearing
                self.sweep.after = self._compose(self.look, self.behind_now, now)
""", "")
        text = re.sub(r"(?m)^(?:BLOCK|GREENS) = .*\n", "", text)
        text = re.sub(r", way = (APPEAR|SWAP|OPEN|VANISH|GLITCH_SWAP), \"\w+\"", r" = \1", text)
        # The glitch and the crack are Nicole's own.
        text = swap(text, "def __init__(self, guest=None):", "def __init__(self):")
        text = between(text, "        self.guest = ", "        self.jobs = ", "")
        text = swap(text, " | self.guest", "")
        text = between(text, "CRACK = ", "GLITCH, GLITCH_BLOCK", "")
        text = between(text, "        self.cracked, self.calm", "        self.heard = ", "")
        text = between(text, "    def crack(", "    def bubble(", "")
        text = swap(text, " or self.cracked) else 0.033", ") else 0.033")
        text = between(text, "        if self.cracked and look.text", "        picture[:, look.start:, :3]", "")
        text = between(text, "        if look.ticker and look.ticker.beat", "        size, edge = logo", "")
        text = between(text, "    def _draw_crack(", "    def _beat(", "")
        text = between(text, "    def _beat(", "    def _glitch_power(", "")
        text = between(text, "GLITCH, GLITCH_BLOCK", "WORD = 0.16", "")
        text = between(text, "    def _glitch_power(", "    def _prepare_words(", "")
        text = between(text, "        falling_apart = bool(", "        if job is None:\n            if not old:", "")
        text = between(text, "            if falling_apart:\n                length", "        self.old, self.look = old, new", "")
        text = between(text, "        if ticker.glitch:", "        part = part * part * (3", "")
        text = between(text, "                if ticker and glitch:", "                new.scroll = self.scroll", "")
        text = between(text, "        if self.glitch:\n            self._break_up", "        self.output.pixels", "")
        for old, new in ((" With glitch, the time the song ends, they break up instead. That can also be\n        (time, how strong, picture): then the picture takes the place of her face, and jumps with each word.", ""), (", words=None, glitch=None):", ", words=None):"),
                         ("self.spoken, words, glitch))", "self.spoken, words))"), ("spoken, words, glitch = job", "spoken, words = job"),
                         ("self.kept, self.glitch = (None, None), None", "self.kept = None, None"), (" or self.glitch) else 0.033", ") else 0.033"),
                         (", left=left, glitch=False, beat=False)", ", left=left)"),
                         ("        if isinstance(glitch, tuple) and glitch[2]:\n            face = glitch[2].name\n            self.faces[face] = self.faces.get(face) or self._load_face(glitch[2])\n", "")):
            text = swap(text, old, new)
        text = swap(text, "new, length, way = None, VANISH, \"vanish\"", "new, length = None, VANISH")
        text = swap(text, "SPRAY = 64, 52        # room to the left of the bar and below it for loose blocks", "SPRAY = 0, 0")
    if name == "songlines.py":  # the videos and the glitch are Nicole's own
        text = swap(text, "from songvideo import SongVideo, length\n", "")
        text = between(text, "        self.video, self.videos", "        try:\n            if not FILE", "")
        text = between(text, "                        self.videos = [", "                    at += EARLY", "")
        text = between(text, "                else:\n                    self._play_video(None)", "                time.sleep(0.15", "")
        text = swap(text, "(mine or self.videos) or self.video.wanted else 0.3)  # a video can start right with the song", "mine else 1)")
        text = swap(text, "                self.video.stop()\n                time.sleep(10)\n        self.video.close()\n", "                time.sleep(10)\n")
        text = between(text, "    def _play_video(", "    def _show(", "")
        text = between(text, "GLITCH = re.compile", "EARLY = ", "")
        text = between(text, "def doubled(", "def is_song(", "")
        text = between(text, "                                broken = ", "                                self._show(words, min(", "")
        text = between(text, "        style, words = ", "        print(f\"(Song line", "")
        text = between(text, "        if glitch:", "        self.overlay.show(words", "")
        text = between(text, ",\n                                           (title, began", "\n                    before = at", ")")
        for old, new in (('[word.split(")+(")[0] for word in GLITCH.sub("", words).split()], last', "words.split(), last"), ("stay, times, glitch):", "stay, times):"),
                         (", glitch=glitch and (glitch[1], 1.8 if style[1] else 1, PICTURES / style[2] if style[2] else None))", ")"),
                         ('                                starts = doubled(GLITCH.sub("", words).split(), starts)\n', ""), ('PICTURES = FILE.parent / "pictures"\n', ""), ("from spotify import card\n", "")):
            text = swap(text, old, new)
    if name == "hey_claude.py":  # how she turns into Nicole
        text = swap(text, 'OTHER, HELLO = "Noelle", "Back at full speed."', 'OTHER, HELLO = "@@OTHER@@", "Oh! Um, hi there!"')
        # Nicole's bar cracks and fades. Noelle's stays, and Nicole glitches it into hers.
        text = between(text, "            overlay.calm = True\n            overlay.show(\"Thorn", "        told = TIMERS.answer(text)",
                       "            overlay.show(\"Overclock\", seconds=6)\n            time.sleep(0.4)  # until the bar has changed\n            return make_room(bar_stays=True)\n")
        text = between(text, "def arrive(", "def listen(", "")
        text = swap(text, "Overlay(before and before.faces.get(\"happy\"))", "Overlay()")
        text = between(text, "    if before and swapped is True:", "        before.close()\n    if swapped ==", "    if before:\n")
        text = swap(text, "    elif swapped and not before:", "    elif swapped:")
        text = between(text, "SWAP = re.compile(", "IN_TRAY = ", 'SWAP = re.compile(r"(?:go |activate |now )?(?:over|oh?ver)[ -]?(?:c?lock|cloak|clog|glock|clark)(?:ed|ing|s)?(?: yourself| mode| now| please)?(?: over[ -]?clock)?", re.I)\n')
        text = swap(text, '(SWAP_HINT if icon else "") + ', "")
        assert all(part in text for part in ("TIMERS.answer(", "TIMERS.take(", "INBOX.answer(", "INBOX.mark(", "CONTACTS.wants(text)", "overlay.think()"))  # nothing else was cut
    if name == "voice.py":  # close to Nicole's voice, but a little brighter
        text = swap(text, "MIX = {}  # other", 'MIX = {"af_sarah": 0.25, "af_jessica": 0.25}  # other')
    if name == "jokes.py":
        text = swap(text, "What do you call a lynx in a computer? Me. That was not a joke, I am simply proud of it.",
                    "What do you call a reindeer with bad manners? Rude-olph. Sorry, that one is terrible.")
    if name == "quick.py":
        text = swap(text, "(nicole|claude)", f"({NAMES})")
    if name == "README.md":
        text = re.sub(r"  `glitch: \.\.\.` breaks.*\n", "", text)
        text = swap(text, '"Nicole, equip the Thorn Ring" turns her into Noelle, and "Noelle, overclock" turns her back.', '"Noelle, overclock" turns her into @@OTHER@@, and "@@OTHER@@, equip the Thorn Ring" turns her back.')
        text = swap(text, '("Hey Nicole" and "Hey Claude" work too)', '("Hey Noelle" works too)')
        text = re.sub(r"- Her faces are the pictures.*\n", "- Her picture is `faces/happy.png`. Add wink, wonder, worried or unamused.png there to give her more faces.\n", text)
        text = text.replace(" and she shows `faces/unamused.png`", "")
        text = text.replace("- FL Studio questions", "- With your own copy of the FL Studio manual, FL Studio questions")
        text = text.replace("- She knows your D&D character, and reads", "- Give her the link to your D&D character sheet, and she reads")
    text = text.replace(".hey-claude", ".noelle").replace("Start Hey Claude", "Start Noelle")
    return text.replace("Nicole", "Noelle").replace("nicole", "noelle").replace("NICOLE", "NOELLE").replace("@@OTHER@@", "Nicole")


def build(who):
    """All files of one of them, as {name: contents}."""
    files = {}
    for file in sorted(APP.rglob("*")):
        inside = file.relative_to(APP)
        if not file.is_file() or {"installer", "mockups", "original", "videos", "__pycache__"} & set(inside.parts) or file.suffix == ".zip" \
                or file.name in ("wa.png", "files.json", "Song lines.txt", "nicole says the names.wav"):
            continue
        name, data = inside.as_posix(), file.read_bytes()
        if name in YOURS:  # only the explanation, not your names
            data = ("".join(line for line in data.decode().splitlines(True) if line.startswith("#") or not line.strip()).rstrip() + "\n").encode()
        if who == "noelle":
            if inside.parts[0] == "faces" or name in ("pictures/crack.png", "pictures/wa.png", "sounds/swap.wav", "sounds/overclock.wav", "songvideo.py"):
                continue
            if inside.parent == Path(".") and file.suffix in (".py", ".ps1", ".bat", ".md", ".txt"):
                data = noelle(name, data.decode()).encode()
            name = name.replace("Start Hey Claude", "Start Noelle")
        files[name] = data
    if who == "noelle":
        files["faces/happy.png"] = (HERE / "noelle" / "happy.png").read_bytes()
        files["faces/tray.ico"] = (HERE / "noelle" / "tray.ico").read_bytes()
        for sound in ("mhm.wav", "uhhuh.wav"):  # Nicole's, a little higher
            files[f"sounds/{sound}"] = (HERE / "noelle" / sound).read_bytes()
        files["sounds/listening.wav"] = (HERE / "noelle" / "listening.wav").read_bytes()  # when she hears her name
    listed = {name: hashlib.sha256(data).hexdigest() for name, data in files.items() if name not in YOURS}
    files["files.json"] = json.dumps({"from": f"{WEB}{who}/", "version": int(time.time()), "files": listed}, indent=1).encode()
    return files


def windows(file, **words):
    """A file for the other PC, with the line ends Windows likes."""
    text = (HERE / file).read_text(encoding="ascii")
    for word, value in words.items():
        text = text.replace(word, value)
    return text.replace("\n", "\r\n").encode()


def main():
    both = {who: build(who) for who in ("nicole", "noelle")}
    freeze = subprocess.run([sys.executable, "-m", "pip", "freeze"], capture_output=True, text=True, check=True).stdout.encode()
    shared = {"install.ps1": windows("install.ps1"), "versions.txt": freeze}
    everything = {**shared, "README.md": (HERE / "README for GitHub.md").read_bytes(), ".gitattributes": b"* -text\n"}
    for who, files in both.items():
        everything[f"Install {who.title()}.bat"] = windows("Install.bat", WHO=who.title())
        everything.update({f"{who}/{name}": data for name, data in files.items()})
    for file in sorted(HERE.rglob("*")):
        if file.is_file() and "__pycache__" not in file.parts:
            everything["installer/" + file.relative_to(HERE).as_posix()] = file.read_bytes()

    REPO.mkdir(exist_ok=True)
    for old in REPO.rglob("*"):
        name = old.relative_to(REPO).as_posix()
        if old.is_file() and not name.startswith(".git/") and name not in everything:
            old.unlink()
    for name, data in everything.items():
        (REPO / name).parent.mkdir(parents=True, exist_ok=True)
        (REPO / name).write_bytes(data)
    # Nicole here has all of this already, so updates only bring what others changed.
    (APP / "files.json").write_bytes(both["nicole"]["files.json"])

    # The Noelle on this PC, for swapping. She keeps the pictures she has here.
    for name, data in both["noelle"].items():
        file = APP.parent / "Noelle" / name
        if not (file.exists() and (name in YOURS or name == "faces/happy.png")):
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)

    out, top = APP / "Noelle for another PC.zip", "Noelle for another PC/"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in {**shared, "Install Noelle.bat": everything["Install Noelle.bat"], "READ ME FIRST.txt": windows("READ ME FIRST.txt"),
                           **{f"noelle/{name}": data for name, data in both["noelle"].items()}}.items():
            z.writestr(top + name, data)
    print(f"{len(everything)} files for GitHub, {sum(map(len, everything.values())) / 1e6:.1f} MB. {out.name}: {out.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
