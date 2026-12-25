"""Timers, alarms and reminders: "10 minute timer", "wake me up at 7", "remind me at 6 to call Mom".

They are kept in timers.json in her data folder, so they go on after an update, a swap or a restart. She has to be running to ring."""
import datetime
import json
import math
import re
import time

COUNT_FROM = 10     # the last seconds count down in the bar
RING_FOR = 45       # seconds a timer or alarm goes on ringing
EVERY = 3.0         # seconds from one ring to the next
LONGEST = 24 * 3600  # for a timer
SNOOZE_FOR = 5 * 60

ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "ninety": 90}
UNIT = {"s": 1, "m": 60, "h": 3600}
UNITS = r"(?P<unit>seconds?|secs?|minutes?|mins?|hours?|hrs?)"
PIECE = re.compile(rf"(?P<n>\d+(?:\.\d+)?) ?{UNITS}\b", re.I)
LENGTH = re.compile(rf"{PIECE.pattern.replace('(?P<n>', '(?:').replace('(?P<unit>', '(?:')}(?:(?:,? and |, | ){PIECE.pattern.replace('(?P<n>', '(?:').replace('(?P<unit>', '(?:')})*", re.I)
DAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
DAY = rf"(?:(?:on |this |next )?(?P<day>{'|'.join(DAYS)})|(?P<tomorrow>tomorrow)|today)"
PART = r"(?:in the (?P<part>morning|afternoon|evening)|(?P<night>tonight|at night))"
CLOCK = re.compile(rf"\b(?:{DAY},? ?)?(?:{PART},? ?)?(?:at|for|by) (?:about )?(?:(?P<hour>\d{{1,2}})(?:[:. ]?(?P<minute>[0-5]\d))?(?: ?o'?clock)?(?! ?(?:{UNITS.replace('(?P<unit>', '(?:')}|%|\.?\d))"
                   rf"|(?P<named>noon|midnight))(?: ?(?P<half>[ap])\.?m\b\.?)?(?: {PART.replace('<part>', '<part2>').replace('<night>', '<night2>')})?"
                   rf"(?:,? {DAY.replace('<day>', '<day2>').replace('<tomorrow>', '<tomorrow2>')})?", re.I)

PLEASE = re.compile(r"^(?:(?:please|can you|could you|would you|will you|okay|ok|hey|and|now)[, ]+)+|[, ]+(?:please|for me)$", re.I)
NOT_MINE = re.compile(r"^(?:play|queue|put on|what(?:'s| is) an?|how (?:do|does|did|can|to))\b", re.I)
TIMER = re.compile(r"\btimers?\b", re.I)
ALARM = re.compile(r"\b(?:set|make|add|start) (?:me )?(?:an? |the |my )?alarm\b|^(?:an? )?alarm (?:at|for|in)\b|^wake me(?: up)?\b", re.I)
REMIND = re.compile(r"^(?:.{0,40}?\b)?(?:remind me|set (?:me )?a reminder)\b", re.I)
KINDS = r"(?P<kind>timers?|alarms?|reminders?)"
CANCEL = re.compile(rf"^(?:cancel|stop|delete|remove|clear|end|turn off|forget)\b.*\b{KINDS}\b", re.I)
LEFT = re.compile(rf"\bhow (?:much (?:time|longer)|long|many (?:minutes|seconds))\b.*\b(?:left|remaining|to go|{KINDS})\b|\btime left\b|^(?:check|show)(?: me)? (?:my |the )?{KINDS.replace('<kind>', '<kind2>')}\b"
                  rf"|\b(?:what|which|any|do i have)\b.*\b{KINDS.replace('<kind>', '<kind3>')}\b", re.I)
MORE = re.compile(r"^(?:add|give (?:me|it)) (?P<more>.+?)(?: more)?(?: (?:to|on) (?:the |my )?(?P<which>.*?) ?timer)?$", re.I)
SNOOZE = re.compile(r"^(?:snooze|remind me again|remind me later)\b", re.I)


class Due(Exception):
    """Raised while she waits for her name, when something is due."""


def digits(text):
    """Number words as digits, and "an hour and a half" as "1.5 hours"."""
    text = re.sub(r"(?<=\w)-(?=[a-zA-Z])", " ", text)
    text = re.sub(rf"\b({'|'.join(TENS)})(?: ({'|'.join(ONES[1:10])}))?\b", lambda m: str(TENS[m[1].lower()] + (ONES.index(m[2].lower()) if m[2] else 0)), text, flags=re.I)
    text = re.sub(rf"\b({'|'.join(sorted(set(ONES) - {'one'}, key=len, reverse=True))})\b", lambda m: str(ONES.index(m[1].lower())), text, flags=re.I)
    text = re.sub(r"(?<=\bat )one\b|(?<=\bfor )one\b|\bone(?= (?:second|minute|hour|and a half|o'?clock|[ap]\.?m)|-?(?:minute|hour))", "1", text, flags=re.I)
    text = re.sub(r"\b(half|quarter) (past|to) (\d{1,2})\b", lambda m: f"{int(m[3]) - (m[2].lower() == 'to') or 12}:"
                  + ("30" if m[1].lower() == "half" else "15" if m[2].lower() == "past" else "45"), text, flags=re.I)
    text = re.sub(r"\b(?:a )?half (?:an? )?hour\b", "30 minutes", text, flags=re.I)
    text = re.sub(r"\b(?:a )?quarter of an hour\b", "15 minutes", text, flags=re.I)
    text = re.sub(r"\bhalf a minute\b", "30 seconds", text, flags=re.I)
    text = re.sub(r"\ba couple(?: of)?(?= (?:min|sec|hour))", "2", text, flags=re.I)
    text = re.sub(r"\ban?(?= (?:second|minute|hour)s?\b)", "1", text, flags=re.I)
    text = re.sub(rf"\b(\d+) and a half {UNITS}", r"\1.5 \2", text, flags=re.I)
    return re.sub(rf"\b(\d+) {UNITS} and a half\b", r"\1.5 \2", text, flags=re.I)


def length_in(text):
    """(seconds, the text without it), or (None, text)."""
    found = LENGTH.search(text)
    if not found:
        return None, text
    seconds = sum(float(piece["n"]) * UNIT[piece["unit"][0].lower()] for piece in PIECE.finditer(found[0]))
    return seconds, f"{text[:found.start()]} {text[found.end():]}"


def clock_in(text, now):
    """(the moment it is next that time, the text without it), or (None, text)."""
    found = max(CLOCK.finditer(text), key=lambda one: bool(re.search(r"\bat\b|\d:\d\d", one[0], re.I)), default=None)  # not "for 2 people"
    if not found:
        return None, text
    today, hour, minute = datetime.datetime.fromtimestamp(now), int(found["hour"] or 12), int(found["minute"] or 0)
    if hour > 23:
        return None, text
    part = (found["part"] or found["part2"] or ("evening" if found["night"] or found["night2"] else "")).lower()
    half = (found["half"] or "").lower() or {"morning": "a", "afternoon": "p", "evening": "p"}.get(part, "")
    if found["named"]:
        half = "p" if found["named"].lower() == "noon" else "a"
    day, tomorrow = found["day"] or found["day2"], found["tomorrow"] or found["tomorrow2"]
    ahead = 1 if tomorrow else (DAYS.index(day.lower()) - today.weekday()) % 7 if day else 0
    if half and hour <= 12:
        hours = [hour % 12 + (12 if half == "p" else 0)]
    elif hour > 12 or hour == 0:
        hours = [hour]
    elif ahead:
        hours = [hour if 7 <= hour <= 12 else hour + 12]  # "tomorrow at 9" is in the morning, "at 3" isn't
    else:
        hours = [hour % 12, hour % 12 + 12]  # whichever comes first
    rest = f"{text[:found.start()]} {text[found.end():]}"
    for days in (ahead, ahead + (7 if day else 1)):
        for one in hours:
            at = (today + datetime.timedelta(days=days)).replace(hour=one, minute=minute, second=0, microsecond=0)
            if at.timestamp() > now:
                return at.timestamp(), rest
    return None, text


def say_length(seconds, one=False):
    """600 as "10 minutes", or "10 minute" with one, as in "10 minute timer"."""
    seconds = round(seconds)
    pieces = [(seconds // 3600, "hour"), (seconds % 3600 // 60, "minute"), (seconds % 60, "second")]
    return " and ".join(f"{n} {unit}{'' if one or n == 1 else 's'}" for n, unit in pieces if n) or "0 seconds"


def say_clock(at, now):
    """At what time something is, and on which day if that isn't today."""
    when, today = datetime.datetime.fromtimestamp(at), datetime.datetime.fromtimestamp(now)
    days = (when.date() - today.date()).days
    return f"{when.hour % 12 or 12}:{when:%M} {when:%p}" + ("" if not days else " tomorrow" if days == 1 else f" on {when:%A}")


def to_you(words):
    """"call my mom" as she says it: "call your mom"."""
    swap = {"my": "your", "i": "you", "me": "you", "i'm": "you're", "mine": "yours", "myself": "yourself", "i've": "you've", "i'll": "you'll"}
    return re.sub(r"[\w']+", lambda m: swap.get(m[0].lower(), m[0]), words)


class Timers:
    def __init__(self, folder, clock=time.time):
        self.file, self.clock, self.counted = folder / "timers.json", clock, None
        self.rang = None  # when the last one rang, and which it was
        try:
            self.all = [one for one in json.loads(self.file.read_text(encoding="utf-8")) if {"at", "kind", "what", "long"} <= set(one)]
        except (OSError, ValueError, TypeError):
            self.all = []

    def _save(self):
        self.all.sort(key=lambda one: one["at"])
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps(self.all), encoding="utf-8")

    def _name(self, one):
        if one["kind"] == "timer":
            return f"{one['what']} timer" if one["what"] else f"{say_length(one['long'], one=True)} timer"
        return f"{say_clock(one['at'], self.clock())} alarm" if one["kind"] == "alarm" else f"reminder “{one['what']}”"

    # ---- what you ask for ----

    def answer(self, text):
        """(title, line below it, whether to say it), or None if it isn't about timers."""
        text = text.strip(" .!?")
        while PLEASE.search(text):
            text = PLEASE.sub("", text)
        if NOT_MINE.match(text):
            return None
        plain, now = digits(text), self.clock()
        if SNOOZE.match(plain) and self.rang and now - self.rang[0] < 600:
            seconds = length_in(plain)[0] or SNOOZE_FOR
            one = self.rang[1]
            self.rang = None
            self.all.append({**one, "at": now + seconds})
            self._save()
            return say_length(seconds), "Snoozed", False
        if CANCEL.match(plain):
            return self._cancel(plain)
        if LEFT.search(plain) and not re.search(r"\bspells?\b", plain, re.I) and not (TIMER.search(plain) and re.match(r"(?:set|start)\b", plain, re.I)):
            return self._left(plain)
        more = MORE.match(plain)
        if more and self._timers():
            seconds, rest = length_in(re.sub(r" more\b", "", more["more"]))
            if seconds and not re.search(r"\w", rest):
                one = self._find(more["which"] or "", self._timers()) or self._timers()[0]
                one["at"], one["long"] = one["at"] + seconds, one["long"] + seconds
                self._save()
                return f"{say_length(one['at'] - now)} left", f"Added {say_length(seconds)}", False
        if REMIND.match(plain):
            return self._remind(plain, now)
        if ALARM.search(plain):
            at, _ = clock_in(plain, now)
            if at and re.match(r"wake\b", plain, re.I) and not re.search(r"\d ?[ap]\.?m\b|\b(?:afternoon|evening|tonight|night|noon)\b", plain, re.I) and (
                    datetime.datetime.fromtimestamp(at).hour in range(16, 24)):  # people wake up in the morning
                at = clock_in(f"{plain} in the morning", now)[0] or at
            seconds, _ = length_in(plain)
            if not at and not seconds:
                return "When should it ring? Say it all at once, like: wake me up at 7.", "", True
            return self._add(at or now + seconds, "alarm", "", 0)
        if TIMER.search(plain):
            return self._timer(plain, now)
        return None

    def _add(self, at, kind, what, long):
        self.all.append({"at": at, "kind": kind, "what": what, "long": long})
        self._save()
        if kind == "timer":
            return say_length(long), (f"{what[:1].upper()}{what[1:]} timer" if what else "Timer") + " started", False
        when = say_clock(at, self.clock())
        return (when, "Alarm set", False) if kind == "alarm" else (what[:1].upper() + what[1:], f"Reminder for {when}", False)

    def _timer(self, text, now):
        text = re.sub(r"\bfor (\d+)$", r"for \1 minutes", text)  # "a timer for 5"
        seconds, rest = length_in(text)
        if not seconds:
            if re.match(r"(?:set|start|make|add|give me|i need)\b|(?:an? )?timer$", text, re.I):
                at, _ = clock_in(text, now)
                return self._add(at, "alarm", "", 0) if at else ("How long? Say it all at once, like: 10 minute timer.", "", True)
            return None
        if seconds > LONGEST:
            return "That's too long for a timer. Ask me for a reminder instead.", "", True
        name = re.search(r"\btimer\b.*?\b(?:called|named|for) (?:the |my |an? )?(?P<a>[a-z][\w' ]*)$", " ".join(rest.split()), re.I)
        name = name["a"] if name else re.sub(r"\btimer\b.*|\b(?:set|start|make|add|give|need|create|me|i|an?|the|my|for|of|new|another)\b", " ", rest, flags=re.I)
        name = re.sub(r"^(?:called|named) ", "", " ".join(re.findall(r"[\w']+", name)), flags=re.I)
        return self._add(now + seconds, "timer", name if len(name) <= 30 else "", seconds)

    def _remind(self, text, now):
        at, rest = clock_in(text, now)
        if not at:
            seconds, rest = length_in(text)
            at = now + seconds if seconds else None
        if not at:
            day = re.search(rf"\b(?:(?:on |this |next )?(?P<day>tomorrow|{'|'.join(DAYS)})(?: morning)?|(?P<night>tonight))\b", text, re.I)
            if day:
                at, rest = clock_in("at 8 tonight" if day["night"] else f"{day['day']} at 9", now)[0], f"{text[:day.start()]} {text[day.end():]}"
        if not at:
            if re.search(r"\b(?:remind me|reminder)\b(?! (?:what|who|how|why|when|where|which)\b).*?\b(?:to|about|that)\b|\breminder$", text, re.I):
                return "When? Say it all at once, like: remind me at 6 to call Mom.", "", True
            return None  # "remind me what that spell does"
        rest = " ".join(rest.split())
        what = re.search(r"\b(?:remind me|reminder)\b(?: (?:in|at|on|for))?,? ?(?:(?:to|that|about) )?(?P<a>.*)$", rest, re.I)["a"]
        what = re.sub(r"[ ,]+(?:in|at|on|for|by|and)$|^(?:to|that|about) ", "", what.strip(" ,"), flags=re.I).strip(" ,")
        return self._add(at, "reminder", to_you(what), 0) if what else self._add(at, "alarm", "", 0)

    def _timers(self):
        return [one for one in self.all if one["kind"] == "timer"]

    def _find(self, words, among):
        """The one that is meant by its name or its length."""
        said = {w for w in re.findall(r"[\w']+", words.lower())} - {"the", "my", "a", "to", "for", "timer", "reminder", "alarm", "minute", "hour", "second"}
        best = max(among, key=lambda one: len(said & set(re.findall(r"[\w']+", self._name(one).lower()))), default=None)
        return best if best and said & set(re.findall(r"[\w']+", self._name(best).lower())) else None

    def _cancel(self, text):
        word = re.search(KINDS, text, re.I)["kind"].lower()
        kind, many = word.rstrip("s"), word.endswith("s") or bool(re.search(r"\ball\b|\bevery\b", text, re.I))
        among = [one for one in self.all if one["kind"] == kind]
        if not among:
            if self.rang and self.clock() - self.rang[0] < 60:  # it was ringing just now
                return "Stopped", "", False
            return f"You have no {kind}s.", "", True
        named = self._find(re.sub(r"^\w+", "", to_you(text)), among)
        gone = [named] if named else among if many or len(among) == 1 else None
        if not gone:
            return f"Which one? You have {self._list(among)}.", "", True
        self.all = [one for one in self.all if not any(one is other for other in gone)]
        self._save()
        name = self._name(gone[0])
        return (f"{name[:1].upper()}{name[1:]}" if len(gone) == 1 else f"{len(gone)} {kind}s"), "Cancelled", False

    def _list(self, some):
        now, said = self.clock(), []
        for one in some[:4]:
            name = self._name(one)
            name = "an alarm" if one["kind"] == "alarm" else f"{'an' if re.match(r'(?:8|11|18)|[aeio]', name) else 'a'} {name}"
            said.append(f"{name} with {say_length(max(one['at'] - now, 0))} left" if one["kind"] == "timer" else f"{name} at {say_clock(one['at'], now)}")
        return said[0] if len(said) == 1 else ", ".join(said[:-1]) + " and " + said[-1]

    def _left(self, text):
        found = re.search(KINDS, text, re.I)
        if not found and not self._timers():
            return None  # "how much time is left in this song"
        if not found and re.search(r"\b(?:song|book|chapter|album|video|movie)\b", text, re.I):
            return None
        kind = found["kind"].lower().rstrip("s") if found else "timer"
        among = [one for one in self.all if one["kind"] == kind]
        if not among:
            return f"You have no {kind}s.", "", True
        one = self._find(text, among) if len(among) > 1 else among[0]
        if one and kind == "timer":
            return f"{say_length(max(one['at'] - self.clock(), 0))} left on your {self._name(one)}.", "", True
        return f"You have {self._list([one] if one else among)}.", "", True

    # ---- when it's time ----

    def check(self, overlay=None, late=0):
        """Raises Due when something is due, and lets the last seconds count down in the bar while it's free."""
        if not self.all:
            return
        left = self.all[0]["at"] - self.clock()
        if left <= -late:
            raise Due
        if overlay and self.all[0]["kind"] == "timer" and 2 < left <= COUNT_FROM + 0.8 and self.counted != self.all[0]["at"] and (
                not overlay.look and overlay.jobs.empty()):
            self.counted, first, now = self.all[0]["at"], math.ceil(left - 0.8), time.perf_counter()
            overlay.show(" ".join(str(n) for n in range(first, 0, -1)), seconds=left + 0.6, casual=True, words=[now + left - n for n in range(first, 0, -1)])

    def take(self):
        """What is due: (title, line below it, what to say, whether it goes on ringing). It is then off the list."""
        one = self.all.pop(0)
        late, self.rang = self.clock() - one["at"], (self.clock(), one)
        self._save()
        name = self._name(one)
        if one["kind"] == "reminder":
            title, below, say = one["what"][:1].upper() + one["what"][1:], "Reminder", f"Reminder: {one['what']}."
        elif one["kind"] == "alarm":
            title, below = say_clock(one["at"], one["at"]), "Alarm"
            say = f"It's {title}."
        else:
            title, below, say = "Time's up!", name[:1].upper() + name[1:], f"Your {name} is done."
        if late > 90:
            ago = f"{say_length(late // 60 * 60)} ago"
            return title, f"{below} · {ago}", f"{say.rstrip('.')}. That was {ago}." if one["kind"] != "alarm" else f"Your {title} alarm was {ago}.", False
        return title, below, say, one["kind"] != "reminder"


def ring(voice, say, goes_on):
    """Ring, say what it's for, and ring on. Raises Interrupted when you stop it, just like when she talks."""
    until = time.monotonic() + (RING_FOR if goes_on else EVERY * 1.5)
    voice.ring()
    voice.say(say)
    while time.monotonic() < until:
        voice.ring()
        voice.wait(EVERY)
