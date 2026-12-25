"""Answers FL Studio questions from the FL Studio manual, a personal copy of which is kept in the data folder."""
import collections
import re
import time

import rules
from rules import FOLLOW_UP, MORE, words

NAMED = re.compile(r"\b(?:f\.? ?l\.?(?: studio)?|fl ?studios?|(?:f|e)ff? ?(?:el|l) studio|fruity ?loops?|image[- ]line)(?![\w'])", re.I)
# Words that are about making music in FL, not about listening to it
STRONG = re.compile(
    r"\b(?:piano roll|channel racks?|step sequencer|automation clips?|pattern clips?|audio clips?|ghost notes?|side ?chain\w*|"
    r"mixer(?: tracks?)?|quanti[sz]e\w*|time ?stretch\w*|asio|vsts?|midi|flp|zgame ?editor|edison|gross ?beat|sytrus|"
    r"harmor|harmless|flex|fpc|slicex|fruity \w+|maximus|newtone|pitcher|vocodex|patcher|direct ?wave|3x ?osc|sakura|luxe ?verb|"
    r"serum|riff machine|arpeggiat\w+|stamp tool|slip edit\w*|stem separat\w+|playlist (?:tracks?|clips?|window)|"
    r"buffer (?:size|length)|underruns?|sound ?fonts?|sample rate|bit ?crush\w*|low[- ]?(?:cut|pass)|high[- ]?(?:cut|pass)|"
    r"parametric|eq|equali[sz]er|limiter|compressor|reverb|vocoder|lfo|envelope|oscillators?|wet level|export (?:a |an |my |the )?(?:wav|mp3|stems?|song|project|beat))\b", re.I)
START = re.compile(r"\W*(?:please |can you |could you )*(?:play|put on|queue|skip)\b(?! ?list)", re.I)
MOBILE = re.compile(r"\bmobile\b", re.I)
LEFT_OUT = re.compile(r"Scripting|DEPRECI?ATED|Credits|Further reading|References|Presets$", re.I)
# How people say it, and how the manual says it
SAME = [(r"\bshort ?cuts?\b", "shortcut keyboard ctrl"), (r"\b(?:make|making) (?:the |a |my )?(?:song|beat|track) (?:louder|loud)\b", "loudness limiter maximize volume"),
        (r"\b(?:export|bounce|save)\b(?=.*\b(?:mp3|wav|song|beat|stems?)\b)", "export render wav mp3"), (r"\bstems\b", "stems split mixer tracks"),
        (r"\b(?:laggy|lagg?ing|crackl\w+|popping|glitch\w*|stutter\w*)\b", "buffer length underruns cpu crackles optimization"),
        (r"\b(?:bpm|speed)\b", "tempo bpm"), (r"\bcopy\b(?=.*\bnotes?\b)", "duplicate copy"), (r"\b(?:side ?chain\w*|duck\w*)\b", "sidechain fruity limiter compressor envelope selector comp tab right-click"),
        (r"\b(?:set ?up|connect|use|plug in) (?:my |a |the )?midi (?:keyboard|controller)\b", "system settings midi input devices enable controller type keyboard"),
        (r"\b(?:add|put) (?:some |a |an )?(?:reverb|delay|effects?|chorus|distortion|eq|compress\w+)\b", "load effect mixer track fx slot select plugin"),
        (r"\bfade out (?:a |the |my )?(?:whole )?(?:song|track|beat)\b", "automation clip master volume fade out"),
        (r"\bauto ?-?tune\b", "pitcher pitch correction newtone"), (r"\bfade[sd]? ?(?:in|out)\b", "fade in out automation clip volume"),
        (r"\b(?:record|recording) (?:my )?(?:voice|vocals?|mic(?:rophone)?)\b", "recording audio microphone mixer input"),
        (r"\breverse\b", "reverse reverses precomputed sampler channel settings"), (r"\bchop\w*\b", "slice chop")]

SYSTEM = """You are Noelle, a warm, polite and precise computer AI, helping the user make music in FL Studio. Answer the question \
using only the parts of the FL Studio manual below, never from memory. Say exactly what to click or press, in order, in one to three short sentences, \
and leave out everything that wasn't asked. Prefer the simplest way. Mention a keyboard shortcut only if the manual gives one for exactly that. It is read aloud, so use no \
markdown, lists, brackets or symbols, and write a shortcut's plus sign as the word plus. Tell the user what to do; you can't do it for them. The question comes from speech recognition, so names may be \
misheard. If the manual below doesn't answer the question, reply only: NOT FOUND

FL STUDIO MANUAL:
"""
WINDOWS = {"playlist": "Playlist", "piano roll": "Piano roll", "mixer": "Mixer", "channel rack": "Channel rack", "step sequencer": "Channel rack"}
OPEN = re.compile(rf"\b(?:open|show|hide|close|see|find|bring up|get to|pull up|toggle)\b(?: up)?(?: the| my)? ({'|'.join(WINDOWS)})(?: window)?\W*$", re.I)
KEYS = r"(?:(?:control|ctrl|shift|alt|command|cmd)\b[ +]*(?:plus )?[ +]*)+(?:[a-z0-9]|f\d+|up|down|left|right|enter|space|delete|insert|home|end|tab)\b|\bf\d{1,2}\b"
NOT_FOUND = "I couldn't find that in the FL Studio manual, so I'd rather not guess."


class Manual(rules.Rules):
    def __init__(self, data_folder):
        super().__init__(data_folder / "fl studio manual.txt")
        if self.sections:
            self.titles = [set(words(title)) for title, _ in self.sections]

    def listen_for(self):
        """Words for the speech recognition to expect."""
        return " In FL Studio, piano roll, mixer." if self.sections else ""

    def _window(self, text):
        """How to open one of the main windows, or None if that isn't the question."""
        asked = OPEN.search(NAMED.sub("", re.sub(r"\b(?:in|on|of|inside)\s+(?=f\.?l|fruity)", "", text, flags=re.I)).rstrip("?.! "))
        if not asked:
            return None
        name = WINDOWS[asked[1].lower()]
        key = next((found[1] for _, body in self.sections if (found := re.search(rf"^{name} \((F\d+)\) - Show", body, re.M))), None)
        return key and f"Press {key} to show or hide the {name.lower()}. It's in the View menu too."

    @staticmethod
    def _keys(text):
        """The keyboard shortcuts in a text, written alike."""
        text = re.sub(r"/opt|/cmd", "", text.lower())
        return {re.sub(r"[ +]|plus", "", keys).replace("control", "ctrl") for keys in re.findall(KEYS, text)}

    def is_about(self, text):
        if not self.sections or START.match(text):
            return False
        if NAMED.search(text):
            return True
        return bool(rules.ASKS.search(text) and STRONG.search(text))

    def look_up(self, question):
        """The parts of the manual that fit the question best, as text."""
        mobile = MOBILE.search(question)
        question = NAMED.sub(" ", question)
        for said, written in SAME:
            question = re.sub(said, written, question, flags=re.I)
        asked, scores = set(words(question)) - {"studio", "want", "need", "way", "please", "noelle", "thing"}, collections.Counter()
        for i, count in enumerate(self.counts):
            title = self.sections[i][0]
            if LEFT_OUT.search(title) or bool(MOBILE.search(title)) != bool(mobile):
                continue
            size = 1.2 * (0.4 + 0.6 * self.lengths[i] / self.average)
            for word in asked:
                if word in count:
                    scores[i] += self.rarity[word] * count[word] * 2.2 / (count[word] + size)
            in_title = asked & self.titles[i]
            if in_title:
                scores[i] += sum(self.rarity[word] for word in in_title) * len(in_title) / len(self.titles[i] or [1])
        text = ""
        for i, _ in scores.most_common(6):
            title, body = self.sections[i]
            space = rules.ROOM + 1500 - len(text)
            if space < 300:
                break
            text += f"## {title}\n{self._shorten(body, asked, min(space, 1700))}\n\n"
        return text

    def answer(self, brain, text, others_time=0.0):
        """The answer to an FL Studio question, or None if it isn't one."""
        about = self.is_about(text)
        follows = (self.last and time.time() - self.last_time < FOLLOW_UP and self.last_time > others_time
                   and MORE.match(text) and not NAMED.search(text) and not rules.NAMED.search(text) and not START.match(text)
                   and (about or not rules.GAME.search(text)) and len(text.split()) < 12)
        if not about and not follows:
            return None
        question = f"{self.last} {text}" if follows else text
        window = self._window(text)
        if window:
            self.last, self.last_time = text, time.time()
            return window
        found = self.look_up(question)
        print("   [fl studio] " + ", ".join(re.findall(r"^## (.+)", found, re.M)))
        reply = brain.read(SYSTEM + found, question)
        if self._keys(reply) - self._keys(found):  # made one up
            reply = brain.read(SYSTEM + found, question + "\n\n(Answer without any keyboard shortcuts.)")
            true = self._keys(found)
            reply = " ".join(part for part in re.split(r"(?<=[.!?]) +", reply) if not self._keys(part) - true)
        self.last, self.last_time = (self.last if follows else text), time.time()
        reply = re.sub(r"\bctrl\b", "Control", reply or "", flags=re.I)
        return NOT_FOUND if not reply or re.search(r"not found|manual (?:does(?:n't| not)|below)", reply, re.I) else reply
