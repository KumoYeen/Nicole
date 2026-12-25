"""Reads a D&D Beyond character as it is right now. This works without signing in while the character is public.

D&D Beyond doesn't promise to keep this address working, so sheet.py can do without it."""
import collections
import html
import re

import requests

ADDRESS = "https://character-service.dndbeyond.com/character/v5/character/"
ABILITIES = ["strength", "dexterity", "constitution", "intelligence", "wisdom", "charisma"]
SKILLS = {"acrobatics": 1, "animal-handling": 4, "arcana": 3, "athletics": 0, "deception": 5, "history": 3, "insight": 4,
          "intimidation": 5, "investigation": 3, "medicine": 4, "nature": 3, "perception": 4, "performance": 5, "persuasion": 5,
          "religion": 3, "sleight-of-hand": 1, "stealth": 1, "survival": 4}
SAVES = {"barbarian": (0, 2), "bard": (1, 5), "cleric": (4, 5), "druid": (3, 4), "fighter": (0, 2), "monk": (0, 1), "paladin": (4, 5),
         "ranger": (0, 1), "rogue": (1, 3), "sorcerer": (2, 5), "warlock": (4, 5), "wizard": (3, 4), "artificer": (2, 3)}
CONDITIONS = dict(enumerate(("blinded", "charmed", "deafened", "exhaustion", "frightened", "grappled", "incapacitated", "invisible",
                             "paralyzed", "petrified", "poisoned", "prone", "restrained", "stunned", "unconscious"), 1))
SLOTS = [(2,), (3,), (4, 2), (4, 3), (4, 3, 2), (4, 3, 3), (4, 3, 3, 1), (4, 3, 3, 2), (4, 3, 3, 3, 1), (4, 3, 3, 3, 2),
         (4, 3, 3, 3, 2, 1), (4, 3, 3, 3, 2, 1), (4, 3, 3, 3, 2, 1, 1), (4, 3, 3, 3, 2, 1, 1), (4, 3, 3, 3, 2, 1, 1, 1),
         (4, 3, 3, 3, 2, 1, 1, 1), (4, 3, 3, 3, 2, 1, 1, 1, 1), (4, 3, 3, 3, 3, 1, 1, 1, 1), (4, 3, 3, 3, 3, 2, 1, 1, 1), (4, 3, 3, 3, 3, 2, 2, 1, 1)]


def fetch(number, web=requests, wait=(3, 8)):
    """The character's data. Raises requests.RequestException if it can't be had."""
    reply = web.get(ADDRESS + number, timeout=wait)
    reply.raise_for_status()
    data = reply.json().get("data")
    if not data or not data.get("classes"):
        raise requests.RequestException("D&D Beyond sent no character")
    return data


def words_of(markup):
    """Text without its formatting."""
    text = re.sub(r"</(?:p|li|h\d|tr|div)>|<br ?/?>", "\n", markup or "")
    text = html.unescape(re.sub(r"<[^>]+>|\{\{[^}]*\}\}", "", text)).replace("\xa0", " ").replace("’", "'")
    return re.sub(r"[ \t]+", " ", re.sub(r"\s*\n\s*", "\n", text)).strip()


def totals(data):
    """The numbers that go up and down, worked out from their parts."""
    worn = {i["definition"]["id"] for i in data["inventory"] if i["equipped"] and (i["isAttuned"] or not i["definition"].get("canAttune"))}
    bonuses = [m for group, items in data["modifiers"].items() for m in items or [] if group != "item" or m["componentId"] in worn]
    value = lambda m: m["fixedValue"] if m["fixedValue"] is not None else m["value"] or 0
    add = lambda name: sum(value(m) for m in bonuses if m["type"] == "bonus" and m["subType"] == name and not m["restriction"])
    has = lambda kind, name: any(m["type"] == kind and m["subType"] == name for m in bonuses)
    level = sum(c["level"] for c in data["classes"])
    bonus = 2 + (level - 1) // 4
    out = {"level": level, "proficiency": bonus}
    mods = []
    for i, ability in enumerate(ABILITIES):
        score = data["overrideStats"][i]["value"] or data["stats"][i]["value"] + (data["bonusStats"][i]["value"] or 0) + add(ability + "-score")
        mods.append((score - 10) // 2)
        out[ability], out[ability + " mod"] = score, mods[i]
        first = next((c["definition"]["name"].lower() for c in data["classes"] if c["isStartingClass"]), "")
        out[ability + " save"] = mods[i] + (bonus if i in SAVES.get(first, ()) else 0) + add("saving-throws") + add(ability + "-saving-throws")
    for skill, ability in SKILLS.items():
        times = 2 if has("expertise", skill) else 1 if has("proficiency", skill) else 0
        out[skill] = mods[ability] + times * bonus + add("ability-checks") + add(skill)
    out["max hp"] = data["overrideHitPoints"] or (
        data["baseHitPoints"] + (data["bonusHitPoints"] or 0) + (mods[2] + add("hit-points-per-level")) * level)
    out["initiative"] = mods[1] + add("initiative") + (bonus if any(f["definition"]["name"] == "Alert" for f in data["feats"]) else 0)
    armor = [i["definition"] for i in data["inventory"] if i["equipped"] and i["definition"].get("armorClass")]
    body = max((a["armorClass"] + {1: mods[1], 2: min(mods[1], 2)}.get(a["armorTypeId"], 0) for a in armor if a["armorTypeId"] != 4), default=10 + mods[1])
    out["ac"] = body + max((a["armorClass"] for a in armor if a["armorTypeId"] == 4), default=0) + add("armor-class")
    out["spell"] = bonus + max((mods[c["definition"]["spellCastingAbilityId"] - 1] for c in data["classes"] if c["definition"].get("spellCastingAbilityId")), default=0)
    return out


def slots(data):
    """How many spell slots there are and how many are used, by level."""
    caster = 0
    for c in data["classes"]:
        name = c["definition"]["name"].lower()
        half = name in ("ranger", "paladin")
        caster += 0 if name in ("warlock", "barbarian", "fighter", "monk", "rogue") else c["level"] // 2 if half else c["level"]
    most = SLOTS[min(caster, 20) - 1] if caster else ()
    used = {s["level"]: s["used"] for s in data["spellSlots"]}
    return {n: (count, min(used.get(n, 0), count)) for n, count in enumerate(most, 1)}


def uses(data, bonus):
    """Features with a limited number of uses: name -> (most, used, when they come back)."""
    found = {}
    for group in data["actions"].values():
        for action in group or []:
            limit = action.get("limitedUse")
            if limit:
                most = (limit.get("maxUses") or 0) + (bonus if limit.get("useProficiencyBonus") else 0)
                if most > 0:
                    found[action["name"]] = most, limit.get("numberUsed") or 0, {1: "a short rest", 2: "a long rest"}.get(limit.get("resetType"), "")
    return found


def items(data):
    """What is carried: name -> (count, description, worn or not). Uses the names the player gave things."""
    renamed = {(v["valueId"], v["valueTypeId"]): v["value"] for v in data["characterValues"] if v["typeId"] == 8}
    found = collections.OrderedDict()
    for item in data["inventory"]:
        thing = item["definition"]
        name = renamed.get((str(item["id"]), str(item["entityTypeId"])), thing["name"])
        about = words_of(thing.get("description"))
        charge = item.get("limitedUse")
        if charge and charge.get("maxUses") and charge.get("resetType") != "Consumable":
            about += f"\nCharges left now: {charge['maxUses'] - (charge.get('numberUsed') or 0)} of {charge['maxUses']}."
        if item["isAttuned"]:
            about += "\nYou are attuned to it."
        count = found[name][0] if name in found else 0
        found[name] = count + item["quantity"], about, item["equipped"] or (name in found and found[name][2])
    for item in data["customItems"]:
        about = " ".join(filter(None, (item["description"], item["notes"])))
        found[item["name"]] = found.get(item["name"], (0,))[0] + (item["quantity"] or 1), about, False
    return found


def spells(data):
    """Spells that are ready to cast: name -> (level, class, description)."""
    names = {c["id"]: c["definition"]["name"] for c in data["classes"]}
    found = {}
    for group in data["classSpells"]:
        owner = names.get(group["characterClassId"], "")
        for spell in group["spells"]:
            thing = spell["definition"]
            if thing["level"] == 0 or spell["prepared"] or spell["alwaysPrepared"] or owner in ("Ranger", "Bard", "Sorcerer", "Warlock"):
                found[thing["name"]] = thing["level"], owner, words_of(thing.get("description"))
    return found


def features(data):
    """Class features and feats reached so far: name -> description."""
    found = {}
    for c in data["classes"]:
        for part in (c["definition"], c["subclassDefinition"] or {}):
            for feature in part.get("classFeatures") or []:
                if feature["requiredLevel"] <= c["level"]:
                    found[feature["name"]] = words_of(feature["description"])
    found.update((f["definition"]["name"], words_of(f["definition"]["description"])) for f in data["feats"])
    return found
