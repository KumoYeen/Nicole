"""Knows your D&D character. The PDF that D&D Beyond makes of the sheet gives the basics, and live.py what changed since."""
import collections
import difflib
import json
import re
import time

import requests

import live
from rules import ASKS, FOLLOW_UP, GAME, MORE, MUSIC, START, words

LINK = re.compile(r"https://www\.dndbeyond\.com/sheet-pdfs/[\w-]+_(\d+)\.pdf")
FRESH = 15  # seconds before looking at D&D Beyond again
TEXT = rb"\((?:[^()\\]|\\.|\((?:[^()\\]|\\.|\((?:[^()\\]|\\.)*\))*\))*\)|<[0-9A-Fa-f\s]*>"


def decode(raw):
    """Turn a piece of text from a PDF into normal text."""
    if raw[:1] == b"<":
        data = bytes.fromhex(raw[1:-1].decode("ascii"))
    else:
        short = {b"n": b"\n", b"r": b"\n", b"t": b" ", b"b": b"", b"f": b""}
        data = re.sub(rb"\\([0-7]{1,3}|\r?\n|.)", lambda m: bytes([int(m[1], 8) & 255]) if m[1].isdigit()
                      else b"" if m[1] in (b"\n", b"\r\n") else short.get(m[1], m[1]), raw[1:-1], flags=re.S)
    text = data.decode("utf-16", "replace") if data[:2] in (b"\xfe\xff", b"\xff\xfe") else data.decode("cp1252", "replace")
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("’", "'").strip()


def read_boxes(pdf):
    """The filled-in boxes of the sheet as (name, text), in the order they're in the file."""
    boxes = []
    for item in re.finditer(rb"(?:^|\n)\d+ 0 obj\r?\n(.*?)\r?\nendobj", pdf, re.S):
        if b"/Widget" in item[1]:
            name = re.search(rb"/T ?(" + TEXT + rb")", item[1], re.S)
            value = re.search(rb"/V ?(" + TEXT + rb")", item[1], re.S)
            if name and value and decode(value[1]):
                boxes.append((decode(name[1]), decode(value[1])))
    return boxes


SKILLS = {name: re.sub(r"[^a-z]", "", name) for name in (
    "acrobatics", "animal handling", "arcana", "athletics", "deception", "history", "insight", "intimidation",
    "investigation", "medicine", "nature", "perception", "performance", "persuasion", "religion", "sleight of hand",
    "stealth", "survival")}
SKILLS["animal handling"] = "animal"  # what its box is called
ABILITIES = {"strength": "STR", "dexterity": "DEX", "constitution": "CON", "intelligence": "INT", "wisdom": "WIS", "charisma": "CHA"}
LEVELS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9}
MINE = re.compile(r"\b(?:my|mine|i|i'm|i've|me)\b", re.I)
OWN = re.compile(r"\b(?:my|do i have|have i got|am i|how many times can i|can i use|i use|do i (?:know|get|speak|look))\b", re.I)
WHO = re.compile(r"\b(?:who(?:'s| is| are| was)|what(?:'s| is| are| was| does| do)|tell me|where(?:'s| is)|how|do i know|remind me)\b", re.I)
# How people ask, and the words on the sheet
SAME = [(r"\b(?:old|birthday)\b", "age"), (r"\b(?:afraid|scared|fears?|phobia)\b", "thalassophobia terrified"),
        (r"\b(?:from|born|grew up|hometown)\b", "town adopted raised"), (r"\b(?:bracelet|mimic)\b", "wearing bracelet mimic named"),
        (r"\b(?:wear|wearing|clothes|outfit)\b", "wearing dark armor cloak"), (r"\b(?:tall|height)\b", "height")]
UPDATE = re.compile(r"\b(?:update|refresh|reload|re-?read|study|sync)\b.*\b(?:character|stat|sheet|stats)\b", re.I)
SYSTEM = """You are Noelle, a calm, warm and precise computer AI, helping the user at their Dungeons & Dragons table. Below are parts \
of the sheet of the character they play. "You" means that character. Answer the question using only the sheet, in one or two short \
sentences, with no markdown or lists, because it is read aloud. Use its exact numbers. The question comes from speech recognition, so \
names may be misheard. Say you and your for the character, never he or she. If the sheet doesn't answer the question, reply only: NOT FOUND

SHEET:
"""


def join(things):
    things = list(things)
    return things[0] if len(things) == 1 else ", ".join(things[:-1]) + " and " + things[-1]


class Sheet:
    def __init__(self, folder, rules):
        self.file, self.link_file, self.rules = folder / "character.json", folder / "character link.txt", rules
        self.live_file, self.web = folder / "character live.json", requests.Session()
        self.last, self.last_time, self.boxes = "", 0.0, []
        self.data, self.base, self.synced = None, None, 0.0
        try:
            kept = json.loads(self.live_file.read_text(encoding="utf-8"))
            self.data, self.base = kept["now"], kept["base"]
        except (OSError, ValueError, KeyError):
            pass  # never synced
        try:
            self._study(json.loads(self.file.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass  # no character yet

    def _link(self):
        try:
            return LINK.search(self.link_file.read_text(encoding="utf-8"))
        except OSError:
            return None

    def sync(self, new_sheet=False):
        """Look at the character on D&D Beyond. Returns whether anything changed."""
        link = self._link()
        if not link or time.time() - self.synced < FRESH and not new_sheet:
            return False
        try:
            data = live.fetch(link[1], self.web)
            now = live.totals(data)
        except (requests.RequestException, KeyError, TypeError, ValueError, IndexError) as error:
            print(f"   Couldn't sync with D&D Beyond, so this is from last time: {type(error).__name__}: {error}")
            self.synced = time.time()  # don't make every question wait
            return False
        self.synced = time.time()
        changed = not self.data or data.get("dateModified") != self.data.get("dateModified") or data != self.data
        if new_sheet or not self.base:
            self.base = now
            changed = True
        if changed:
            self.data = data
            self.live_file.write_text(json.dumps({"now": data, "base": self.base}), encoding="utf-8")
            if self.boxes:
                self._study(self.boxes)
        return changed

    def update(self):
        """Fetch the sheet from D&D Beyond again. Returns what to say."""
        link = self._link()
        if not link:
            return "I don't have a link to your character sheet yet."
        try:
            reply = requests.get(link[0], timeout=30)
            boxes = read_boxes(reply.content) if reply.ok else []
        except requests.RequestException as error:
            print(f"   {error}")
            boxes = []
        if not dict(boxes).get("CharacterName"):
            return "I couldn't get your sheet from D&D Beyond, so I kept the one I have."
        old = dict(self.boxes)
        self.file.write_text(json.dumps(boxes), encoding="utf-8")
        self.boxes = boxes
        self.sync(new_sheet=True)
        self._study(boxes)
        changed = [f"{label} is now {self.box[name]}" for name, label in
                   (("CLASS  LEVEL", "class"), ("MaxHP", "hit points"), ("AC", "armor class")) if old and old.get(name) != self.box.get(name)]
        return f"I've read {self.name}'s sheet." + (f" Your {join(changed)}." if changed else "")

    # ---- reading the sheet ----

    def _study(self, boxes):
        self.boxes = [tuple(box) for box in boxes]
        self.box = {}
        for name, value in self.boxes:
            self.box.setdefault(re.sub(r"\s+$", "", name), value)
        box = self.box
        if self.data:
            self._update_boxes(live.totals(self.data))
        self.name = box.get("CharacterName", "")
        self.simple = {re.sub(r"[^a-z]", "", name.lower()): value for name, value in box.items()}

        self.attacks = []
        for i in range(1, 7):
            name = box.get("Wpn Name" if i == 1 else f"Wpn Name {i}")
            if name:
                notes = box.get(f"Wpn Notes {i}", "")
                extra = re.match(r"\+(\d*d\d+ \w+)", notes)
                damage = box.get(f"Wpn{i} Damage", "") + (f" plus {extra[1]}" if extra else "")
                self.attacks.append((name, box.get(f"Wpn{i} AtkBonus", ""), damage.lower(), notes))
        self.items = {}
        for i in range(200):
            name = box.get(f"Eq Name{i}")
            if name:
                self.items.setdefault(name, box.get(f"Eq Qty{i}", "1"))
        self.spells, level = {}, ""
        self.slots = {}
        for name, value in self.boxes:
            if name.startswith("spellHeader"):
                level = value.strip("= ").replace("CANTRIPS", "Cantrip").replace("LEVEL", "level")
            elif name.startswith("spellSlotHeader") and level[:1].isdigit():
                self.slots[int(level[0])] = int(re.match(r"\d*", value)[0] or 0)
            elif re.match(r"spellName\d", name):
                get = lambda part, i=name[9:]: box.get(f"spell{part}{i}", "--")
                source = get("Source")
                ready = level == "Cantrip" or get("Prepared") == "P" or "Always" in source or "Ranger" in source
                facts = (f"{level} spell. {source}. Casting time {get('CastingTime')}. Range {get('Range')}. Duration {get('Duration')}. "
                         f"Save or attack: {get('SaveHit')}. " + ("Ready to cast." if ready else "Not marked as prepared."))
                known = self.spells.get(re.sub(r" \[R\]$", "", value))
                if not known or ready and not known[1]:
                    self.spells[re.sub(r" \[R\]$", "", value)] = level, ready, facts

        self.about, self.uses, self.used_slots = {}, {}, {}
        if self.data:
            self._update_things()

        # The descriptions run on from one box into the next
        text = ""
        for name, value in self.boxes:
            if name.startswith("FeaturesTraits"):
                text += ("\n" if value.startswith(("*", "=", "|")) else " " if text else "") + value
        self.features = {}
        for part in re.split(r"\n\s*(?=\* .+ • )", "\n" + re.sub(r"\n*=== .+? ===", "", text)):
            title, _, body = part.strip().partition("\n")
            title = re.sub(r"^\* | • .*$", "", title).strip()
            if title:
                self.features[title] = (self.features.get(title, "") + "\n" + re.sub(r"\s*\n\s*", "\n", body)).strip()

        for title, body in (live.features(self.data) if self.data else {}).items():
            self.features.setdefault(title.replace("’", "'"), body)  # learned since the PDF was made

        numbers = ", ".join(f"{a.title()} {box.get(s)}" for a, s in ABILITIES.items())
        self.summary = (
            f"{self.name}, {box.get('CLASS  LEVEL')} {box.get('RACE')}, background {box.get('BACKGROUND')}. Armor Class {box.get('AC')}. "
            f"Hit points {box.get('MaxHP')}. Speed {box.get('Speed')}. {numbers}. Spell save DC {box.get('spellSaveDC0')}.")
        if self.data:
            self.summary += f" Right now: {self._health()} {self._conditions()}"
        self.sections = {**self.features}
        self.sections["Attacks and weapons"] = "\n".join(f"{n}: {hit} to hit, {damage}. {notes}" for n, hit, damage, notes in self.attacks)
        self.sections["Inventory, equipment and items carried"] = ", ".join(
            f"{count} {n}" if count != "1" else n for n, count in self.items.items())
        self.sections["Proficiencies, languages, tools"] = box.get("ProficienciesLang", "").replace("=", "")
        self.sections["Looks and appearance"] = "\n".join(
            [f"{k.title()}: {box[k]}" for k in ("GENDER", "AGE", "SIZE", "HEIGHT", "WEIGHT", "SKIN", "EYES", "HAIR") if k in box] + [box.get("Appearance", "")])
        self.sections["Personality, ideals, bonds, flaws, faith"] = "\n".join(
            f"{k.strip()}: {box[k]}" for k in ("ALIGNMENT", "FAITH", "PersonalityTraits", "Ideals", "Bonds", "Flaws") if k in box)
        story = {"Allies, friends and organizations": "AlliesOrganizations", "Backstory, family and home": "Backstory",
                 "Notes, visions, dreams and family": "AdditionalNotes1", "More notes": "AdditionalNotes2"}
        for title, name in story.items():
            self.sections[title] = box.get(name, "")
        # "His husband Tom, Ben, and his family" would make the model think Ben is a husband too
        self.sections = {t: re.sub(r"\b(husband|wife|partner|sister|brother) ([A-Z]\w+),", r"\1, whose name is \2. Also", b)
                         for t, b in self.sections.items() if b.strip()}
        # People and places in the story, to spot in a question
        told = " \n".join(self.sections.get(t, "") for t in (*story, "Looks and appearance")) + box.get("Bonds", "")
        told += box.get("Enemies", "")
        self.sections["Enemies"] = box.get("Enemies", "")
        self.people = {w.lower() for w in re.findall(r"(?:(?<=[a-z,] )|(?<=\n))([A-Z][a-z]{3,})\b(?=[ ]?[-(]|[ ,.']|\n|$)", told)}
        self.people -= {"activation", "good", "from", "after", "then", "last", "lawn", "male", "medium", "easily",
                        "surroundings", "underground", "having", "members", "eventually", "adopted", "right", "failure", "crafting",
                        "routine", "prayer", "copy", "wearing", "gods", "biological", "chicken", "loud", "green", "brown", "shoulder", "cloaked",
                        "size", "eyes", "hair", "skin", "weight", "height", "gender", "with", "giant", "figure", "this", "that", "they", "when", "the"}
        self.people.add("bracelet")
        self.told = "\n".join(box.get(n, "") for n in ("AlliesOrganizations", "Enemies", "Bonds", "AdditionalNotes1", "AdditionalNotes2", "Backstory", "Appearance"))
        # Words like "night" and "dragon" are in the rules too, so they only count in "who is ...?"
        self.common = {w for w in self.people if w in getattr(self.rules, "rarity", {})}

    def _update_boxes(self, now):
        """Bring the numbers and stories of the PDF up to date."""
        box, data, signed = self.box, self.data, lambda n: f"{n:+d}"
        for ability, short in ABILITIES.items():
            box[short] = str(now[ability])
            box[next((k for k in box if k.lower() == short.lower() + "mod"), short + "mod")] = signed(now[ability + " mod"])
            box["ST " + ability.title()] = signed(now[ability + " save"])
        for skill, key in SKILLS.items():
            name = next((k for k in box if re.sub(r"[^a-z]", "", k.lower()) == key), skill)
            box[name] = signed(now[skill.replace(" ", "-")])
        box.update({"AC": str(now["ac"]), "MaxHP": str(now["max hp"]), "Init": signed(now["initiative"]), "ProfBonus": signed(now["proficiency"]),
                    "Passive1": str(10 + now["perception"]), "Passive2": str(10 + now["insight"]), "Passive3": str(10 + now["investigation"]),
                    "spellSaveDC0": str(8 + now["spell"]), "spellAtkBonus0": signed(now["spell"]),
                    "CLASS  LEVEL": " / ".join(f"{c['definition']['name']} {c['level']}" for c in data["classes"]),
                    "Total": " + ".join(f"{c['level']}d{c['definition']['hitDice']}" for c in data["classes"])})
        box.update({c.upper(): str(n) for c, n in data["currencies"].items()})
        for i in range(1, 7):  # weapons get better along with you
            key = next((k for k in box if re.fullmatch(rf"Wpn{i} AtkBonus", k)), None)
            if key and self.base and re.fullmatch(r"[+-]\d+", box[key]):
                box[key] = signed(int(box[key]) + now["dexterity mod"] + now["proficiency"] - self.base["dexterity mod"] - self.base["proficiency"])
        notes, traits = data["notes"], data["traits"]
        told = {"GENDER": data["gender"], "AGE": data["age"], "HEIGHT": data["height"], "WEIGHT": data["weight"], "SKIN": data["skin"],
                "EYES": data["eyes"], "HAIR": data["hair"], "FAITH": data["faith"], "PersonalityTraits": traits.get("personalityTraits"),
                "Ideals": traits.get("ideals"), "Bonds": traits.get("bonds"), "Flaws": traits.get("flaws"), "Appearance": traits.get("appearance"),
                "Backstory": notes.get("backstory"), "AdditionalNotes1": "\n".join(filter(None, (notes.get("otherNotes"), notes.get("personalPossessions"), notes.get("otherHoldings")))),
                "AlliesOrganizations": "\n".join(filter(None, (notes.get("allies"), notes.get("organizations")))), "Enemies": notes.get("enemies")}
        for name, text in told.items():
            if text:
                box[name] = str(text).replace("’", "'").strip()
        if told["AdditionalNotes1"]:
            box.pop("AdditionalNotes2", None)  # the PDF splits them over two boxes

    def _update_things(self):
        """What is carried, prepared and used up right now."""
        data = self.data
        carried = live.items(data)
        self.items = {name: str(count) for name, (count, _, _) in carried.items()}
        self.about = {name: about for name, (_, about, _) in carried.items() if about}
        self.used_slots = live.slots(data)
        self.slots = {level: most for level, (most, _) in self.used_slots.items()}
        ready = live.spells(data)
        always = {n for n, (_, _, facts) in self.spells.items() if "Always" in facts}
        named = ["Cantrip", "1st level", "2nd level", "3rd level"] + [f"{n}th level" for n in range(4, 10)]
        for name, (level, _, facts) in self.spells.items():
            can = name in ready or name in always
            facts = re.sub(r"(?:Ready to cast|Not marked as prepared)\.$", "Ready to cast." if can else "Not prepared.", facts)
            self.spells[name] = level, can, facts
        for name, (level, owner, about) in ready.items():
            facts = self.spells[name][2] if name in self.spells else f"{named[level]} spell. {owner}. Ready to cast."
            self.spells[name] = named[level], True, facts + "\n" + about
        real = " ".join(self.features_named())
        self.uses = {name: use for name, use in live.uses(data, live.totals(data)["proficiency"]).items() if name in real or name == "Luck Points"}

    def features_named(self):
        return [m for name, value in self.boxes if name.startswith("FeaturesTraits") for m in re.findall(r"\* (.+?) •", value)]

    def _health(self):
        data, most = self.data, int(self.box["MaxHP"])
        left, extra = most - (data["removedHitPoints"] or 0), data["temporaryHitPoints"] or 0
        reply = f"You're at full health, {most} hit points" if left >= most else f"You have {left} of {most} hit points left"
        return reply + (f", plus {extra} temporary." if extra else ".")

    def _conditions(self):
        has = [live.CONDITIONS.get(c["id"], "") + (f" level {c['level']}" if c["id"] == 4 else "") for c in self.data["conditions"]]
        return f"You have {join(has)}." if has == [h for h in has if h.startswith("exhaustion")] and has else f"You're {join(has)}." if has else "You have no conditions."

    def listen_for(self):
        """Names that help the speech engine hear questions right."""
        if not self.boxes:
            return ""
        names = [self.name] + [a[0] for a in self.attacks[:2]]
        return f" {', '.join(names)}."

    # ---- answering ----

    def _named(self, text, names, alike=0.8):
        """The names said in the text, allowing for mishearing, longest first."""
        spoken = re.findall(r"[\w'+-]+", text.lower())
        squash = lambda t: re.sub(r"[^a-z0-9]", "", re.sub(r"\(.*?\)|, \+\d|^\w+ divinity: ", "", t.lower()))
        by_sound, found = {squash(n): n for n in names}, []
        for size in range(min(5, len(spoken)), 0, -1):
            for i in range(len(spoken) - size + 1):
                said = squash(" ".join(spoken[i:i + size]))
                near = [n for n in (said, said.rstrip("s"), said + "s") if n in by_sound]
                if not near and len(said) >= 8:
                    near = [n for n in difflib.get_close_matches(said, by_sound, 1, alike) if abs(len(n) - len(said)) < 4]
                if near and by_sound[near[0]] not in found and not any(near[0] in squash(f) for f in found):
                    found.append(by_sound[near[0]])
        return found

    def _things_in(self, text):
        """Features, items and weapons said in the text. A weapon's own abilities, such as "Moon's Fury", count as the weapon."""
        powers = {power: item for item, about in self.about.items() for power in re.findall(r"called ([A-Z][\w']+(?: [A-Z][\w']+)+)", about)}
        found = [powers.get(n, n) for n in self._named(text, [*powers, *self.features, *self.items, *(a[0] for a in self.attacks)])]
        return list(dict.fromkeys(found or self._named(text, [a[0] for a in self.attacks], 0.74)))

    def _direct(self, text):
        """Exact answers to simple questions, or None."""
        low, box = text.lower(), self.box
        has = lambda pattern: re.search(rf"\b(?:{pattern})\b", low)
        guns = self._named(text, [a[0] for a in self.attacks], 0.74)
        if guns and not has("spell|slots?|charges?|ability") and has("damage|hits?|attack|roll|range|far|stats?|bonus"):
            name, hit, damage, notes = next(a for a in self.attacks if a[0] == guns[0])
            reach = re.search(r"Range \((\d+)/(\d+)\)", notes)
            if has("range|far") and reach:
                return f"{name} reaches {reach[1]} feet, or {reach[2]} at long range."
            return f"{name} is {hit} to hit, for {damage}."
        if not MINE.search(text):
            return None
        if has("passive"):
            for n, skill in enumerate(("perception", "insight", "investigation"), 1):
                if has(skill):
                    return f"Your passive {skill.title()} is {box.get(f'Passive{n}')}."
        if self.data and has("conditions?|exhausted|exhaustion|poisoned|cursed") and has("my|am i|do i have|have i"):
            return self._conditions()
        if has("enem(?:y|ies)") and has("my") and box.get("Enemies"):
            return f"Your sheet says: {re.sub(chr(10), '. ', box['Enemies'].strip())}."
        if self.data and has("inspiration") and has("have|got|my"):
            return "You have Heroic Inspiration." if self.data["inspiration"] else "You don't have Heroic Inspiration."
        if has("many|left|remaining|uses|any|used"):
            use = self._named(text, self.uses)
            if use:
                most, used, back = self.uses[use[0]]
                left = most - used
                return (f"You have {left} of {most} {'uses of ' if use[0][-1] != 's' or 'Steps' in use[0] or 'Eyes' in use[0] else ''}{use[0]} left"
                        + (f". They come back after {back}." if back and left < most else "."))
        if has("spell slots?|slots"):
            level = next((n for word, n in LEVELS.items() if has(word)), None) or next((int(n) for n in re.findall(r"\b([1-9])(?:st|nd|rd|th)?\b", low)), None)
            if level:
                most, used = self.used_slots.get(level, (self.slots.get(level, 0), 0))
                if not most:
                    return f"You have no level {level} spell slots."
                return f"You have {most - used or 'none'} of your {most} level {level} spell slots left."
            left = {n: self.used_slots.get(n, (most, 0)) for n, most in sorted(self.slots.items())}
            return "You have " + join(f"{most - used} level {n}" for n, (most, used) in left.items()) + " spell slots left."
        if has("spell|spellcasting|casting") and has("dc|save|difficulty"):
            return f"Your spell save DC is {box.get('spellSaveDC0', '').split(' /')[0]}."
        if has("spell attack"):
            return f"Your spell attack bonus is {box.get('spellAtkBonus0', '').split(' /')[0]}."
        ability = next((a for a in ABILITIES if has(a) or has(ABILITIES[a].lower())), None)
        if ability and has("sav(?:e|es|ing)"):
            return f"Your {ability.title()} saving throw is {box.get('ST ' + ability.title())}."
        skill = next((s for s in SKILLS if has(s)), None)
        if skill and not has("sav(?:e|es|ing)|advantage"):
            proficient = "proficient" in low and (", and you're proficient" if SKILLS[skill].replace("animal", "animalhandling") + "prof" in self.simple else ", and you're not proficient")
            return f"Your {skill.title().replace(' Of ', ' of ')} is {self.simple.get(SKILLS[skill])}{proficient or ''}."
        if ability and not has("proficient|check"):
            modifier = next(v for k, v in box.items() if k.lower() == ABILITIES[ability].lower() + "mod")
            return f"Your {ability.title()} is {box.get(ABILITIES[ability])}, so your modifier is {modifier}."
        if has("initiative"):
            return f"Your initiative is {box.get('Init')}."
        if has("proficiency bonus"):
            return f"Your proficiency bonus is {box.get('ProfBonus')}."
        if has("ac|armou?r class"):
            return f"Your armor class is {box.get('AC')}."
        if has("hit di(?:c?e)"):
            return f"Your hit dice are {box.get('Total', '').replace('+', 'and')}."
        if has("hp|hit points?|health") and has("my|i have|have i"):
            return f"Your maximum is {box.get('MaxHP')} hit points." if not self.data or has("max|maximum|total") else self._health()
        if has("speed|move") and has("my|can i move") and not has("fly|flying"):
            return f"Your speed is {re.match(r'[0-9]+', box.get('Speed', '0'))[0]} feet."
        if has("resistances?|resistant"):
            return f"You're resistant to {join(re.findall(r'[A-Z]+', box.get('Defenses', '').split('-')[-1], re.I)).lower()}."
        if has("gold|money|coins?|silver|platinum|electrum|copper"):
            coins = [f"{box[c]} {n}" for c, n in (("PP", "platinum"), ("GP", "gold"), ("EP", "electrum"), ("SP", "silver"), ("CP", "copper")) if box.get(c, "0") != "0"]
            return f"You have {join(coins)}." if coins else "You have no coins."
        if has("what (?:level|class)|my (?:level|class)"):
            return f"You're a {box.get('CLASS  LEVEL', '').replace(' / ', ' and ')}."
        spell = self._named(text, self.spells)
        if spell and has("prepared|cast|know|have|ready"):
            level, ready, facts = self.spells[spell[0]]
            what = "a cantrip, so you can always cast it" if level == "Cantrip" else "ready to cast" if ready else "on your list, but it isn't prepared right now"
            return f"{spell[0]} is {what}."
        if has("spells|cantrips") and has("prepared|have|know|what"):
            wanted = [n for n, (level, ready, _) in self.spells.items() if ready and (level == "Cantrip") == bool(has("cantrips"))]
            return (f"Your cantrips are " if has("cantrips") else "You have these ready: ") + join(wanted) + "."
        if has("weapons?|guns?|attacks|revolvers?|pistols?") and has("what|which|tell"):
            guns = [a for a in self.attacks if "Firearms" in a[3]] if has("guns?|revolvers?|pistols?|weapons?") else []
            return "You have " + join(f"{n}, {hit} for {damage}" for n, hit, damage, _ in guns or self.attacks) + "."
        if has("have|got|left|many"):
            item = self._named(text, self.items)
            if item:
                count = self.items[item[0]]
                return f"You have {count} {item[0]}{'' if re.search('s$|wine$|[)]$', item[0], re.I) else 's'}." if count != "1" else f"Yes, you have {'the ' if chr(39) in item[0] else 'one '}{item[0]}."
        return None

    def answer(self, brain, text, rules_time=0.0):
        """The answer to a question about the character, or None if it isn't one."""
        if UPDATE.search(text):
            return self.update()
        if not self.boxes or START.match(text) or MUSIC.search(text):
            return None
        question = text
        follows = self.last_time > rules_time and time.time() - self.last_time < FOLLOW_UP and MORE.match(text)
        if follows:
            kind = " saving throw" if re.search(r"\bsav", self.last, re.I) else " passive" if "passive" in self.last.lower() else ""
            reply = self._direct(re.sub(r"^\W*(?:and |so |okay,? )*(?:what|how) about (?:my )?", "what's my ", text, flags=re.I) + kind)
            question = f"{self.last} {text}"
        else:
            reply = self._direct(text)
        if reply and self.sync() and not follows:
            reply = self._direct(text) or reply  # with what changed on D&D Beyond
        if not reply:
            spoken = set(re.findall(r"[a-z]+", text.lower()))
            by_name = self.name.lower().split()[0] in spoken or re.search(r"\bmy (?:character|sheet|backstory|dm)\b", text, re.I)
            things = self._things_in(question)
            homebrew = [s for s in self._named(question, self.spells) if re.sub(r"[^a-z0-9]", "", s.lower()) not in self.rules.names]
            special = [t for t in things if " " in t or "'" in t]
            who = re.search(r"\bwho(?:'s| is| are| was)\b", text, re.I)
            people = {w for w in self.people if w in spoken and (who or w not in self.common)}
            if things:
                people = set()  # "Moon's Fury" is not about the Moon
            own = OWN.search(text)
            if not (things or by_name or people or homebrew) and re.search(r"\bwhat happens\b|\b(?:if|when) (?:i|my)\b", text, re.I):
                return None  # how the game works, which is for the rules
            if not (follows or by_name or homebrew and ASKS.search(text) or special and ASKS.search(text) or own and (things or GAME.search(text))
                    or people and WHO.search(text) or own and re.search(
                        r"\b(?:husband|sister|brother|sibling|parents|family|wife|god|gods|faith|age|old|eyes?|hair|fur|height|tall|fear|afraid|flaws?|"
                        r"bonds?|ideals?|allies|enem(?:y|ies)|possessions?|visions?|dreams?|inventory|items?|bag|attuned|languages?|tools?|proficien\w+|feats?|features?|bracelet|cloak|wear\w*|look|luck points?)\b", text, re.I)):
                return None
            if self.sync():
                things = self._things_in(question)
            if people and not follows and WHO.search(text):
                reply = self._notes_about(people)
                self.last, self.last_time = text, time.time()
                return reply
            reply = brain.read(SYSTEM + self._look_up(question, things, homebrew), question)
            if not reply or re.search(r"not found|(?:do|does)(?:n't| not) (?:contain|include|mention|specify|provide|say)", reply, re.I):
                if by_name or people or special:
                    return "Your character sheet doesn't say."
                return None  # the rules may know
        self.last, self.last_time = (self.last if follows and reply and not re.match("Your ", reply) else text), time.time()
        return reply

    def _notes_about(self, people):
        """What the sheet says about someone, word for word, because a model gets relationships wrong."""
        notes = []
        lines = [part for line in self.told.split("\n") for part in (re.split(r"(?<=[.!?])\s+", line) if len(line) > 200 else [line])]
        for line in lines:
            if people & set(re.findall(r"[a-z]+", line.lower())):
                line = re.sub(r"^(\w+) \([^)]*\) -", r"\1 -", line)  # "Siobhan (shi vawn) - Sister"
                line = re.sub(r"\s+-+\s*", ", ", re.sub(r"\s+-+\s*(?=\()", " ", line)).strip()
                if line and line not in notes and len(" ".join(notes + [line])) < 420:
                    notes.append(line)
        return "Your sheet says: " + " ".join(n if n[-1] in ".!?" else n + "." for n in notes)

    def _look_up(self, question, things, homebrew):
        """The parts of the sheet that fit the question, as text."""
        # Only the feature that was asked about, because a small model mixes up things that are next to each other
        only = {t: self.features[t] for t in things if t in self.features and (" " in t or len(things) == 1)}
        for thing in things:
            if thing in self.about:
                only[thing] = self.about[thing] + "".join(f"\nNormal attack: {hit} to hit, {damage}." for n, hit, damage, _ in self.attacks if n == thing)
        for spell in homebrew[:2]:
            only[spell] = self.spells[spell][2]
        if only:
            print("   [sheet] " + ", ".join(only))
            return "".join(f"## {title}\n{body}\n\n" for title, body in only.items())
        asked, scores = set(words(question)), collections.Counter()
        for said, written in SAME:
            if re.search(said, question, re.I):
                asked |= set(written.split())
        if not things and not homebrew and not GAME.search(question):  # a question about who they are
            for title in ("Looks and appearance", "Personality, ideals, bonds, flaws, faith", "Backstory, family and home", "Allies, friends and organizations"):
                scores[title] += 1
        for title, body in self.sections.items():
            in_title, in_body = asked & set(words(title)), asked & set(words(body))
            scores[title] += 6 * len(in_title) + 2 * len(in_body) + (30 if title in things else 0)
        if set(things) & (set(self.items) | {a[0] for a in self.attacks}):
            scores["Attacks and weapons"] += 9
        text = f"## Summary\n{self.summary}\n\n" + "".join(f"## {s}\n{self.spells[s][2]}\n\n" for s in homebrew[:3])
        for title, score in scores.most_common(8):
            if score and len(text) + len(self.sections[title]) < 7000:
                text += f"## {title}\n{self.sections[title]}\n\n"
        print("   [sheet] " + ", ".join(re.findall(r"^## (.+)", text, re.M)[1:]))
        return text
