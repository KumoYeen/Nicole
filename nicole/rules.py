"""Answers D&D 5.5e questions from the official free rules (SRD 5.2.1) kept in the rules folder."""
import collections
import difflib
import math
import re
import time
from pathlib import Path

FILE = Path(__file__).parent / "rules" / "srd-5.2.1.txt"
ROOM = 5200  # characters of rules to show the model at once
FOLLOW_UP = 180  # seconds during which "what about ...?" belongs to the last question

NAMED = re.compile(r"\b(?:d ?(?:&|and|n|'n'?) ?d|dungeons (?:and|&) dragons|(?:5|five)(?:\.5| point five|\.5)? ?e\b|5\.5|srd|2024 rules)", re.I)
# Words that hardly come up outside the game
GAME = re.compile(
    r"\b(?:cantrips?|spell slots?|spells?|saving throws?|death saves?|armou?r class|ac|hit points?|hit di(?:c?e)|hp|"
    r"proficiency|short rest|long rest|bonus actions?|reactions?|opportunity attacks?|attack rolls?|sneak attack|"
    r"advantage|disadvantage|initiative|grappl\w+|exhaustion|concentration|multiclass\w*|subclass\w*|feats?|"
    r"stat blocks?|challenge rating|cr|ability scores?|modifiers?|dcs?|d20s?|d\d+|weapon mastery|unarmed strikes?|"
    r"barbarians?|bards?|clerics?|druids?|paladins?|rogues?|sorcerers?|warlocks?|wizards?|tieflings?|dragonborn|"
    r"goliaths?|halflings?|focus points?|finesse|sorcery points?|half cover|wild ?shape|eldritch|smite|rage|darkvision|dungeon master|dm|"
    r"(?:blinded|charmed|frightened|incapacitated|paralyzed|petrified|restrained|stunned|prone|poisoned) condition)\b", re.I)
ASKS = re.compile(r"\b(?:what|how|does|do|can|could|is|are|when|which|who|where|why|if|tell me|explain|describe|remind me)\b", re.I)
ABOUT_ONE = re.compile(r"\b(?:what (?:does|do|is|are|level|happens)|how (?:does|do|much|many|far|long)|explain|describe|tell me about|"
                       r"(?:damage|range|duration|stats?|cost|weight) (?:of|for|on))\b", re.I)
MUSIC = re.compile(r"\b(?:songs?|albums?|playlists?|sings?|sang|singers?|bands?|spotify|music|lyrics|artists?|queue|playing)\b", re.I)
START = re.compile(r"\W*(?:please )?(?:play|put on|pause|skip|queue|roll)\b", re.I)
MORE = re.compile(r"\W*(?:and |so |okay,? )?(?:what about|how about|and|what if|does (?:it|that)|is (?:it|that)|can (?:it|i|they)|how (?:far|long|much) (?:is|does) (?:it|that))\b", re.I)
STOP = set("a an the of in on at to for and or is are was be do does did how what which when who why can could you your i me my "
           "it its with if as by that this there from would should will d&d dnd 5e 5.5e 5.5 rules rule work works tell about "
           "many much happens happen have has get gets use using used one make makes mean means explain dungeons dragons".split())
# How people say it, and how the rules say it
SAME = [(r"\bac\b", "armor class"), (r"\bhp\b", "hit points"), (r"\bcr\b", "challenge rating"), (r"\bxp\b", "experience points xp"),
        (r"\bdeath saves?\b", "death saving throw"), (r"\bcrit(?:ical)?s?\b(?! hit)", "critical hit"), (r"\battacks? of opportunity\b", "opportunity attack"),
        (r"\bcasting two spells\b", "cast spell slot turn"), (r"\bdrink(?:ing)? a (?:healing )?potion\b", "potion bonus action drink"),
        (r"\bhow (?:far|high) (?:can|do|does) (?:i|you|a|my) (?:\w+ )?jump\b", "long jump high jump jumping distance"),
        (r"\blevel(?:l?ing)? up\b", "level gain experience points"), (r"\bgrappl(?:e|es|ing)\b", "grappling grappled")]

SYSTEM = """You are Nicole, a calm, warm and precise computer AI, helping the user at their Dungeons & Dragons 5.5e (2024 rules) table. \
Answer the question using only the rules below, never from memory, because older editions differ. Use the exact numbers in \
the rules. Give just the answer to what was asked, leaving out rules about anything else, in one or two short sentences, with no markdown or lists, because it is read aloud. Say dice like 8d6. If there is an entry for the exact class and level, its numbers are the right ones. The question comes \
from speech recognition, so names may be misheard. If the rules below don't answer the question, reply only: NOT FOUND

RULES:
"""
NOT_FOUND = "That isn't in the free 5.5e rules I have, so I'd rather not guess."


CLASSES = "barbarian bard cleric druid fighter monk paladin ranger rogue sorcerer warlock wizard".split()


def words(text):
    """The words that matter, without plural endings."""
    return [re.sub(r"(?<=\w{3})(?:s|'s)$", "", w) for w in re.findall(r"[a-z0-9+]+(?:'[a-z]+)?", text.lower()) if w not in STOP]


def plain(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


class Rules:
    def __init__(self, file=FILE):
        self.last, self.last_time = "", 0.0
        self.sections = []
        if not file.exists():
            return
        for part in file.read_text(encoding="utf-8").split("\n# ")[1:]:
            title, _, body = part.partition("\n")
            self.sections.append((title.strip(), body.strip()))
        self.counts = [collections.Counter(words(title) * 3 + words(body)) for title, body in self.sections]
        self.lengths = [sum(c.values()) for c in self.counts]
        self.average = sum(self.lengths) / len(self.lengths)
        seen = collections.Counter(word for c in self.counts for word in c)
        self.rarity = {w: math.log(1 + (len(self.sections) - n + 0.5) / (n + 0.5)) for w, n in seen.items()}
        # Names of spells, monsters, items, conditions and so on, to spot in a question even when misheard
        self.names = collections.defaultdict(list)
        for i, (title, _) in enumerate(self.sections):
            name = re.sub(r"\s*[\[(].*$", "", title)
            name = re.sub(r"^\w+ Level \d+: ", "", name)
            if 3 < len(plain(name)) and len(name.split()) <= 5:
                self.names[plain(name)].append(i)

    def named_in(self, question):
        """Sections whose name is said in the question, longest name first."""
        spoken = re.findall(r"[\w'+/-]+", question.lower())
        found = {}
        for size in range(min(5, len(spoken)), 0, -1):
            for i in range(len(spoken) - size + 1):
                chunk = spoken[i:i + size]
                if chunk[0] in STOP or chunk[-1] in STOP:
                    continue
                said = plain("".join(chunk))
                near = [n for n in (said, re.sub("s$", "", said), said + "s") if n in self.names]
                if not near and len(said) >= 7:
                    near = [n for n in difflib.get_close_matches(said, self.names, 1, 0.86) if n[0] == said[0]]
                if near and not any(near[0] in other for other in found):
                    found[near[0]] = len(said)
        return sorted(found, key=found.get, reverse=True)

    def is_about(self, text):
        """Whether this is a question about D&D."""
        if not self.sections or START.match(text) or MUSIC.search(text):
            return False
        text = re.sub(r"^\W*(?:is|are) (?=an? )", "what is ", text, flags=re.I)
        if NAMED.search(text):
            return True
        if not ASKS.search(text):
            return False
        if GAME.search(text):
            return True
        if re.search(rf"\blevel\b.*\b(?:{'|'.join(CLASSES)})s?\b|\b(?:{'|'.join(CLASSES)})s?\b.*\blevel\b", text, re.I):
            return True
        # "What does Fireball do?" Single everyday words, such as "light" or "sleep", need more of a hint.
        return bool(ABOUT_ONE.search(text)) and any(
            self._is_game_thing(i) for name in self.named_in(text) if len(name) >= 6 for i in self.names[name])

    def _is_game_thing(self, i):
        """Spells, monsters and magic items, rather than ordinary headings."""
        return bool(re.match(r"Level \d|\w+ Cantrip|(?:Tiny|Small|Medium|Large|Huge|Gargantuan) |(?:Wondrous Item|Weapon|Armor|Ring|Rod|Staff|Wand|Potion)\b.*,"
                             r"|While you have the|A level \d+ |.{3,40} is (?:a (?:Simple|Martial)|armor)", self.sections[i][1]))

    def look_up(self, question):
        """The parts of the rules that fit the question best, as text."""
        question = NAMED.sub(" ", question)
        for said, written in SAME:
            question = re.sub(said, written, question, flags=re.I)
        asked, scores = words(question), collections.Counter()
        for i, count in enumerate(self.counts):
            size = 1.2 * (0.4 + 0.6 * self.lengths[i] / self.average)
            for word in asked:
                if word in count:
                    scores[i] += self.rarity[word] * count[word] * 2.2 / (count[word] + size)
        says_spell = re.search(r"\b(?:spell|cast|cantrip)", question, re.I)
        for rank, name in enumerate(self.named_in(question)[:4]):
            for i in self.names[name]:
                if not self._is_game_thing(i):
                    scores[i] += 8 / len(self.names[name])
                elif re.match(r"Level \d|\w+ Cantrip", self.sections[i][1]):
                    # Many spells are named after everyday words, such as Jump
                    scores[i] += 20 if says_spell else 14 - rank * 2 if len(name) > 6 else 3
                else:
                    scores[i] += 4 if says_spell else 14 - rank * 2
        wanted = self._class_level(question)
        for i, (title, _) in enumerate(self.sections):
            if title.lower() == wanted:
                scores[i] += 30
            elif re.fullmatch(r"\w+ level \d+", title):
                scores[i] = 0  # another level's numbers would only confuse the model
        text, top = "", max(scores.values(), default=0)
        for i, score in scores.most_common(7):
            if score < top * 0.4:
                break  # hardly related, and would only confuse the model
            title, body = self.sections[i]
            space = ROOM - len(text)
            if space < 300:
                break
            text += f"## {title}\n{self._shorten(body, asked, min(space, 2600))}\n\n"
        return text

    @staticmethod
    def _class_level(question):
        """"rogue level 5" if the question names a class and a level, or None."""
        level = re.search(r"\blevel (\d+)\b|\b(\d+)(?:st|nd|rd|th)[- ]level\b", question, re.I)
        who = re.search(rf"\b({'|'.join(CLASSES)})s?\b", question, re.I)
        return f"{who[1]} level {level[1] or level[2]}".lower() if level and who else None

    @staticmethod
    def _shorten(body, asked, room):
        """Keep the lines that fit the question if a section is too long."""
        if len(body) <= room:
            return body
        lines = body.split("\n")
        worth = sorted(range(len(lines)), key=lambda i: (i > 2, -len(set(words(lines[i])) & set(asked)), i))
        kept, used = set(), 0
        for i in worth:
            if used + len(lines[i]) < room:
                kept.add(i)
                used += len(lines[i]) + 1
        return "\n".join(lines[i] for i in sorted(kept))

    def answer(self, brain, text):
        """The answer to a D&D question, or None if it isn't one."""
        about = self.is_about(text)
        vague = re.match(r"\W*(?:and |so )?(?:what|how) about\b|.*\b(?:it|that|they)\b", text, re.I)
        follows = (time.time() - self.last_time < FOLLOW_UP and MORE.match(text) and not MUSIC.search(text)
                   and (vague or not about))
        if not follows and not about:
            return None
        question = f"{self.last} {text}" if follows else text
        found = self.look_up(question)
        print("   [rules] " + ", ".join(re.findall(r"^## (.+)", found, re.M)))
        exact = next((body for title, body in self.sections if title.lower() == self._class_level(question)), "")
        reply = brain.read(SYSTEM + found, f"{question}\n\n(From the class table: {exact})" if exact else question)
        self.last, self.last_time = (self.last if follows else text), time.time()
        return NOT_FOUND if not reply or re.search(r"not found|(?:do|does)(?:n't| not) (?:contain|include|mention|specify|provide)", reply, re.I) else reply
