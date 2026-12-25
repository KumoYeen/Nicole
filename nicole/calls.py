"""Calls someone through your phone: "call Mom". Windows' Phone Link app makes the call, over Bluetooth.

She only calls people in Contacts.txt, in her data folder, and only after you said yes. She doesn't listen during the call."""
import difflib
import os
import re
import subprocess
import threading
import time

HELP = """# The people Nicole can call. Write one per line, like this:
#   name = phone number
# For example (without the #):
#   Mom = 555 010 0199
# Save this file and it works straight away. It stays on this PC.

"""
EMERGENCY = {"911", "112", "999", "000", "111", "988", "110", "119", "118", "933"}
SAME = {"mum": "mom", "mommy": "mom", "mummy": "mom", "mother": "mom", "mama": "mom", "daddy": "dad", "father": "dad", "papa": "dad", "grandmother": "grandma",
        "granny": "grandma", "grandfather": "grandpa"}
END = r"(?:[, ]+(?:please|for me|now|right now|again|back|on (?:my|the) (?:i?phone|cell(?: ?phone)?|mobile)))*"
CALL = re.compile(rf"(?:(?P<verb>call|phone|dial|ring|facetime|cole|coal|kohl)(?: up)?|(?:make|start|place) an? (?:phone )?call to) (?P<who>.+?){END}"
                  rf"|give (?P<who2>.+?) a (?:phone )?(?:call|ring){END}", re.I)
NOT_A_PERSON = re.compile(r"(?:me|it|this|that|these|of|the (?:song|track|artist|singer|band|rapper)|him|her|them|myself|a|an)\b", re.I)
HELP_NOW = re.compile(r"\b(?:police|ambulance|fire (?:department|brigade|service)|emergency|cops)\b", re.I)
YES = re.compile(r"\b(?:yes|yeah|yep|yup|yea|sure|okay|ok|please|do it|go ahead|go for it|correct|right|absolutely|definitely|of course|mm-?hmm?|uh-?huh)\b", re.I)
NO = re.compile(r"\b(?:no|nope|nah|not|don'?t|stop|wait|cancel|never ?mind|later|leave)\b", re.I)

BEGINS, OVER = 4, 3      # seconds of sound that count as a call, and seconds without that end it
NO_SIGN = 45             # after this many seconds without a sign of the call, you have to tell her when it's over
LONGEST = 3 * 3600
WATCH = ("$t=[Windows.ApplicationModel.Calls.PhoneCallManager, Windows.ApplicationModel.Calls, ContentType=WindowsRuntime];"
         "while($true){[Console]::WriteLine([int]$t::IsCallActive);Start-Sleep -Milliseconds 500}")


def says_yes(text):
    """Only a clear yes counts."""
    return bool(YES.search(text)) and not NO.search(text)


def says_no(text):
    return bool(NO.search(text))


def simple(name):
    words = re.sub(r"^(?:my|the) ", "", re.sub(r"[^\w ]", "", name.lower()).strip()).split()
    return " ".join(SAME.get(word, word) for word in words)


class Contacts:
    def __init__(self, folder):
        self.file = folder / "Contacts.txt"
        try:
            if not self.file.exists():
                folder.mkdir(parents=True, exist_ok=True)
                self.file.write_text(HELP, encoding="utf-8")
        except OSError as error:
            print(f"   Couldn't make the contacts list: {error}")

    def all(self):
        """(name, number) for each line. The file is read every time, so edits count at once."""
        try:
            lines = self.file.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        except OSError:
            return []
        pairs = [line.split("=", 1) for line in lines if "=" in line and not line.lstrip().startswith("#")]
        return [(name.strip(), re.sub(r"(?!^\+)\D", "", number.strip())) for name, number in pairs if name.strip()]

    def find(self, who):
        """The (name, number) that is meant, or None."""
        like = lambda one: difflib.SequenceMatcher(None, simple(who), simple(one[0])).ratio()
        best = max(self.all(), key=like, default=None)
        return best if best and like(best) >= 0.8 else None

    def listen_for(self):
        names = [name for name, _ in self.all()][:12]
        return f" Call {', '.join(names)}." if names else ""

    def wants(self, text, sure=True):
        """Who to call, as (name, number), or a reason why not, or None if it isn't about calling someone.

        With sure, only what can't be about anything else, because "call X Y" also gives an artist a name."""
        text = re.sub(r"^(?:(?:hey|please|okay|ok|can you|could you|would you|will you|and|now)[, ]+)+", "", text.strip(" .,!?"), flags=re.I)
        asked = CALL.fullmatch(text)
        if not asked:
            return None
        who = asked["who"] or asked["who2"]
        if re.sub(r"\D", "", who) in EMERGENCY and not re.search(r"[a-z]", who, re.I) or HELP_NOW.search(who):
            return "I can't make emergency calls. Use your phone to call, right now."
        known = self.find(who)
        if known:
            digits = known[1].lstrip("+")
            if digits in EMERGENCY:
                return "I can't make emergency calls. Use your phone to call, right now."
            if not 7 <= len(digits) <= 15:
                return f"The number for {known[0]} doesn't look right. Click my icon, and pick Contacts."
            return known
        if sure or NOT_A_PERSON.match(who) or (asked["verb"] or "call").lower() in ("ring", "cole", "coal", "kohl"):
            return None
        if re.search(r"\d{3}", who):
            return "I only call people in your contacts, in case I mishear a number. Click my icon, and pick Contacts."
        who = re.sub(r"\bmy\b", "your", who, flags=re.I)
        return f"I don't have a number for {who}. Click my icon, pick Contacts, and add it."


def start(number):
    """Phone Link calls right away."""
    os.startfile("tel:" + re.sub(r"(?!^\+)\D", "", number))


class Signs:
    """Whether a call is going on, as far as Windows can tell."""

    def __init__(self):
        self.call = False
        self.helper = None
        try:
            self.helper = subprocess.Popen(["powershell", "-NoProfile", "-Command", WATCH], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                           stdin=subprocess.DEVNULL, text=True, creationflags=subprocess.CREATE_NO_WINDOW)
            threading.Thread(target=self._read, daemon=True).start()
        except OSError:
            pass

    def _read(self):
        for line in self.helper.stdout:
            self.call = line.strip() == "1"
        self.call = False

    def now(self):
        """(whether Windows says there is a call, whether Phone Link makes sound)"""
        from pycaw.pycaw import AudioUtilities
        try:
            sound = any(s.State == 1 and s.Process and s.Process.name().lower().startswith(("phoneexperiencehost", "yourphone")) for s in AudioUtilities.GetAllSessions())
        except Exception:  # a program that just closed
            sound = False
        return self.call, sound

    def close(self):
        if self.helper:
            self.helper.kill()


def wait_until_over(signs, told, no_sign, clock=time.monotonic, sleep=time.sleep):
    """Wait until the call is over. told() is whether you pressed the hotkey. no_sign() is called if there's no way to see the call."""
    began, since, last, seen, warned = clock(), None, 0.0, "", False
    while clock() - began < LONGEST:
        call, sound = signs.now()
        now = clock()
        if call or sound:
            since, last = since or now, now
            if not seen and (call or now - since >= BEGINS):  # a short sound can be a notification
                seen = "call" if call else "sound"
                print(f"(In a call. Seen by its {seen}.)")
        elif now - last > OVER:
            if seen:
                return "over"
            since = None
        if told():
            return "told"
        if not seen and not warned and now - began > NO_SIGN:
            warned = True
            no_sign()
        sleep(0.25)
    return "too long"
