"""Rolls dice: "roll a d20", "roll 2d6 plus 3", "roll a d20 with advantage", "flip a coin"."""
import random
import re

WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
         "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "twenty": 20, "hundred": 100, "a hundred": 100}
NUMBER = r"\d+|a hundred|" + "|".join(sorted((w for w in WORDS if " " not in w), key=len, reverse=True))
ROLL = re.compile(rf"\b(?:roll|throw)(?: me| us)?(?: (?P<count>{NUMBER}))? ?"
                  rf"(?:(?:d|the|dee|-)[ -]?(?P<sides>{NUMBER}|%)s?\b|(?P<plain>(?:the |some )?(?:dice|die))\b)"
                  rf"(?: ?(?P<sign>\+|-|plus|minus) ?(?P<extra>{NUMBER}))?(?P<rest>.*)", re.I)


def number(word, default):
    return default if not word else int(word) if word.isdigit() else WORDS[word.lower()]


def answer(text, dice=random.SystemRandom()):
    """What was rolled, or None if this isn't about rolling dice."""
    if re.match(r"\W*(?:please )?(?:play|put on|queue|cue)\b", text, re.I):
        return None  # a song
    if re.search(r"\b(?:flip|toss)(?: me)? (?:a|the) coin\b", text, re.I):
        return dice.choice(["Heads.", "Tails."])
    found = ROLL.search(text)
    if not found:
        return None
    count = number(found["count"], 1)
    sides = 100 if found["sides"] == "%" else number(found["sides"], 6)
    extra = number(found["extra"], 0) * (-1 if found["sign"] in ("-", "minus") else 1)
    if not 1 <= count <= 100 or not 2 <= sides <= 1000:
        return "I can roll up to 100 dice at once, with 2 to 1000 sides."
    edge = re.search(r"\b(?:dis)?advantage\b", found["rest"], re.I)
    if edge and count <= 2:
        rolls = [dice.randint(1, sides) for _ in range(2)]
        low = edge[0].lower().startswith("dis")
        kept = min(rolls) if low else max(rolls)
        words = f"{kept + extra}. I rolled {rolls[0]} and {rolls[1]}, and kept the {'lower' if low else 'higher'}"
        rolls = [kept]
    else:
        rolls = [dice.randint(1, sides) for _ in range(count)]
        words = f"{sum(rolls) + extra}"
        if 1 < count <= 6:
            words += ". I rolled " + ", ".join(map(str, rolls[:-1])) + f" and {rolls[-1]}"
        elif extra:
            words += f". I rolled {sum(rolls)}"
    if extra:
        words += f", {'plus' if extra > 0 else 'minus'} {abs(extra)}"
    if sides == 20 and len(rolls) == 1 and rolls[0] in (1, 20):
        words += ". Natural 20!" if rolls[0] == 20 else ". Natural 1, I'm sorry"
    return words.rstrip("!") + ("!" if words.endswith("!") else ".")
