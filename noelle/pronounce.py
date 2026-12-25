"""Works out how a song title or artist name is said, whatever language it's in."""
import re
import unicodedata
from collections import namedtuple

# language: (name, code for the sounds, Kokoro's native speaker or None for the usual voice)
LANGUAGES = {
    "en": ("English", "en-us", None), "es": ("Spanish", "es-419", "ef_dora"), "fr": ("French", "fr-fr", "ff_siwis"),
    "it": ("Italian", "it", "if_sara"), "pt": ("Portuguese", "pt-br", "pf_dora"), "hi": ("Hindi", "hi", "hf_alpha"),
    "ja": ("Japanese", None, "jf_alpha"), "zh": ("Chinese", "cmn-latn-pinyin", "zf_xiaoxiao"),
    "ko": ("Korean", "ko", None), "de": ("German", "de", None), "nl": ("Dutch", "nl", None),
    "sv": ("Swedish", "sv", None), "no": ("Norwegian", "nb", None), "da": ("Danish", "da", None),
    "is": ("Icelandic", "is", None), "fi": ("Finnish", "fi", None), "pl": ("Polish", "pl", None),
    "cs": ("Czech", "cs", None), "ro": ("Romanian", "ro", None), "hu": ("Hungarian", "hu", None),
    "tr": ("Turkish", "tr", None), "ru": ("Russian", "ru", None), "uk": ("Ukrainian", "uk", None),
    "el": ("Greek", "el", None), "ar": ("Arabic", "ar", None), "vi": ("Vietnamese", "vi", None),
    "id": ("Indonesian", "id", None), "la": ("Latin", "la", None),
}
SCRIPTS = [("ja", r"[\u3040-\u30ff]"), ("ko", r"[\uac00-\ud7a3]"), ("hi", r"[\u0900-\u097f]"),
           ("uk", r"[іїєґІЇЄҐ]"), ("ru", r"[\u0400-\u04ff]"), ("el", r"[\u0370-\u03ff]"), ("ar", r"[\u0600-\u06ff]")]

Reading = namedtuple("Reading", "text language sounds_like phonemes voice")


def wants(text):
    """Return "song" or "artist" if this asks how to pronounce what's playing, otherwise None."""
    if re.match(r"\W*(play|queue|put on)\b", text, re.I):
        return None
    asks = re.search(r"\bpronounc|\bpronunciation|\bhow (do|would|should|to)\b.*\bsay (this|the|that)\b", text, re.I)
    if not asks:
        return None
    if re.search(r"\b(artist|singer|band|rapper)", text, re.I):
        return "artist"
    return "song" if re.search(r"\b(songs?|tracks?|titles?|this|that|it|it's)\b", text, re.I) else None


def latin(text):
    """Whether every letter is an ordinary Latin one, accents included."""
    return all(unicodedata.name(c, "").startswith(("LATIN", "FEMININE", "MASCULINE")) for c in text if c.isalpha())


def clean_title(title):
    """Drop extras such as "(feat. X)" and "- Remastered 2011"."""
    short = re.sub(r"\s*[(\[](feat|ft|with|from|(\d+ )?remaster\w*|live|(super )?deluxe|expanded|anniversary|bonus|radio)\b[^)\]]*[)\]]", "", title, flags=re.I)
    short = re.sub(r"\s+-\s+.*\b(remaster\w*|version|edit|live|mix|remix|theme|from|mono|stereo|bonus)\b.*$", "", short,
                   flags=re.I)
    return short.strip() or title


def find_language(text, other, choose):
    """choose(question, options) asks the model, which is only needed when the letters don't settle it."""
    for code, letters in SCRIPTS:
        if re.search(letters, text):
            return code
    names = {name: code for code, (name, *_) in LANGUAGES.items()}
    question = (f'{other}\n\nWhat language are the words "{text}" in? '
                "Reply with only the name of the language.")
    if re.search(r"[\u3400-\u9fff]", text):
        return names[choose(question, ["Chinese", "Japanese"])]
    # English comes first because it is the fallback for an answer that isn't on the list.
    return names[choose(question, list(names))] if re.search(r"[^\W\d_]", text) else "en"


def read(text, language, phonemize):
    """phonemize(text, code) gives the sounds. Returns a Reading."""
    name, code, voice = LANGUAGES[language]
    if language == "ja":
        romaji = japanese_letters(text)
        sounds_like = " ".join(respell_japanese(w) for w in romaji.split())
        return Reading(text, name, sounds_like, " ".join(mora_sounds(w) for w in romaji.split()), voice)
    if language == "zh" and re.search(r"[\u3400-\u9fff]", text):
        from pypinyin import Style, lazy_pinyin, pinyin
        marks = {"1": "→", "2": "↗", "3": "↓", "4": "↘"}
        syllables = [s for s in lazy_pinyin(text, style=Style.TONE3) if re.search("[a-z]", s, re.I)]
        phonemes = " ".join(re.sub("[ˈˌ]", "", tidy(phonemize(s if s[-1].isdigit() else s + "5", code))) + marks.get(s[-1], "")
                            for s in syllables)
        return Reading(text, name, " ".join(p[0] for p in pinyin(text)), phonemes, voice)
    phonemes = tidy(phonemize(text, code if language != "zh" else "en-us"))
    if language == "ko" and re.search(r"[\uac00-\ud7a3]", text):
        from korean_romanizer.romanizer import Romanizer
        return Reading(text, name, Romanizer(text).romanize(), phonemes, voice)
    return Reading(text, name, respell(phonemes), phonemes, voice)


# ---- sounds ----

SWAPS = {"tʃ": "ʧ", "dʒ": "ʤ", "tɕ": "ʨ", "dʑ": "ʥ", "ts": "ʦ", "dz": "ʣ", "ħ": "h", "ʕ": "", "ʐ": "ʒ", "ʑ": "ʒ", "ɭ": "l",
         "ø": "ø", "ɵ": "ø", "ɶ": "œ", "ɘ": "ə", "ɞ": "ɜ", "ʏ": "ʊ", "ɮ": "l", "ɬ": "ʃ", "ɦ": "h", "ɱ": "m", "ʙ": "b",
         "ʍ": "w", "ɢ": "ɡ", "ʀ": "ʁ", "ɓ": "b", "ɗ": "d", "ʝ": "j", "ʉ": "u", "ɫ": "l", "g": "ɡ", "q": "k", "ɧ": "ʃ"}
KNOWN = set("AIOQSTWYabcdefhijklmnopqrstuvwxyzæçðøŋœɐɑɒɔɕɖəɚɛɜɟɡɣɤɥɨɪɯɰɲɳɴɸɹɻɽɾʁʂʃʈʊʋʌʎʒʔʝʣʤʥʦʧʨʰʲˈˌː̃βθχᵊᵝᵻ ")


def tidy(sounds):
    """Turn every sound into one Kokoro knows. It silently skips the rest, which would lose whole vowels."""
    sounds = re.sub(r"\([a-z-]+\)|[0-9\-_|.,!?\"“”]", "", sounds)  # language switches, tones, punctuation
    kept = "".join(c for c in unicodedata.normalize("NFD", sounds) if not unicodedata.combining(c) or c == "\u0303")
    kept = kept.replace("c\u0327", "ç")
    for old, new in SWAPS.items():
        kept = kept.replace(old, new)
    return re.sub(r"\s+", " ", "".join(c for c in kept if c in KNOWN)).strip()


VOWELS = {"ɪŋ": "ing", "iː": "ee", "i": "ee", "ɪ": "ih", "ᵻ": "ih", "e": "eh", "ɛ": "eh", "æ": "a", "a": "ah", "ɑ": "ah", "ɐ": "uh",
          "ɒ": "o", "ɔ": "aw", "o": "oh", "ʊ": "uu", "u": "oo", "ʌ": "uh", "ə": "uh", "ᵊ": "uh", "ɜ": "ur", "ɚ": "ur",
          "y": "ew", "ø": "ur", "œ": "ur", "ɯ": "oo", "ɤ": "uh", "ɨ": "ih", "eɪ": "ay", "aɪ": "eye", "ɔɪ": "oy", "oʊ": "oh",
          "aʊ": "ow", "ɛɪ": "ay", "ei": "ay", "ai": "eye", "au": "ow", "oi": "oy", "ɑ̃": "on", "ɔ̃": "on", "ɛ̃": "an",
          "œ̃": "un", "ɪɹ": "eer", "ɛɹ": "air", "ɔːɹ": "or", "ɑːɹ": "ar", "oːɹ": "or"}
CONSONANTS = {"ʃ": "sh", "ʂ": "sh", "ɕ": "sh", "ʒ": "zh", "ʧ": "ch", "ʨ": "ch", "ʤ": "j", "ʥ": "j", "ʦ": "ts", "ʣ": "dz",
              "θ": "th", "ð": "th", "ŋ": "ng", "ɲ": "ny", "ʎ": "ly", "j": "y", "ɥ": "w", "x": "kh", "χ": "kh", "ç": "h",
              "ɣ": "g", "ɡ": "g", "ɟ": "g", "c": "k", "β": "b", "ʁ": "r", "ɹ": "r", "ɻ": "r", "ɾ": "r", "ɽ": "r", "ʋ": "v",
              "ɸ": "f", "ɳ": "n", "ɴ": "n", "ʈ": "t", "ɖ": "d", "ʔ": "", "ʰ": "", "ʲ": "", "ɰ": "w", "ː": ""}


def respell(phonemes):
    """Write sounds the way an English reader would say them, with the stressed part in capitals."""
    return " ".join(filter(None, (_respell_word(w) for w in phonemes.split())))


def _respell_word(word):
    vowels = sorted(VOWELS, key=len, reverse=True)
    parts, stressed, i = [], False, 0  # each part: (is a vowel, spelling, stressed)
    while i < len(word):
        if word[i] in "ˈˌ":
            stressed, i = word[i] == "ˈ", i + 1
            continue
        found = next((v for v in vowels if word.startswith(v, i)), None)
        if found:
            spelling = VOWELS[found]
            if spelling == "eye" and parts and not parts[-1][0]:
                spelling = "igh"
            parts.append((True, spelling, stressed))
            stressed, i = False, i + len(found)
        else:
            spelled = CONSONANTS.get(word[i], word[i] if word[i].isalpha() else "")
            if spelled:
                parts.append((False, spelled, False))
            i += 1
    if not any(p[0] for p in parts):
        return "".join(p[1] for p in parts)
    syllables, waiting = [], []
    for is_vowel, spelling, stress in parts:
        if not is_vowel:
            waiting.append(spelling)
            continue
        if syllables and len(waiting) > 1:
            keep = len(waiting) - (2 if waiting[-1] in ("r", "l", "y", "w") and waiting[-2] not in
                                   ("n", "m", "ng", "r", "l", "s") else 1)
            syllables[-1][0] += "".join(waiting[:keep])
            waiting = waiting[keep:]
        syllables.append(["".join(waiting) + spelling, stress])
        waiting = []
    syllables[-1][0] += "".join(waiting)
    return "-".join(s.upper() if stress and len(syllables) > 1 else s for s, stress in syllables)


# ---- Japanese ----

MORA = re.compile(r"(?:(?:ky|gy|ny|hy|by|py|my|ry|sh|ch|ts|[kgsztdnhbpmyrwfjv])?(?:[aiueo])|n(?![aiueoy])|"
                  r"[kstpcgdbzjf](?=[a-z])|-)", re.I)
MORA_STARTS = {"sh": "ɕ", "ch": "ʨ", "ts": "ʦ", "j": "ʥ", "f": "ɸ", "r": "ɾ", "y": "j", "g": "ɡ", "z": "ʣ", "ky": "kʲ", "gy": "ɡʲ",
               "ny": "ɲ", "hy": "ç", "by": "bʲ", "py": "pʲ", "my": "mʲ", "ry": "ɾʲ"}


def japanese_letters(text):
    import pykakasi
    particles = {"は": "wa", "へ": "e", "を": "o"}
    words = [particles.get(w["orig"], w["hepburn"]) for w in pykakasi.kakasi().convert(text)]
    joined = ""
    for item, word in zip(pykakasi.kakasi().convert(text), words):
        # Verb endings belong to the word before them ("kake" + "ru").
        ending = re.fullmatch(r"[\u3040-\u309f]{1,2}", item["orig"]) and item["orig"] not in "はへをにのがでともなから"
        joined += word if ending or not joined else " " + word
    long_marks = str.maketrans({"ā": "aa", "ī": "ii", "ū": "uu", "ē": "ee", "ō": "ou"})
    return re.sub(r"\s+", " ", re.sub(r"[^a-z\- ]", " ", joined.lower().translate(long_marks))).strip()


def split_morae(word):
    return MORA.findall(word)


def respell_japanese(word):
    syllables, previous = [], ""
    for mora in split_morae(word):
        vowel = mora[-1] if mora[-1] in "aiueo" else ""
        if syllables and (not vowel or (len(mora) == 1 and (vowel == previous or vowel + previous == "uo"))):
            syllables[-1] += mora if mora == "n" else ""  # ends the syllable before it, or only makes it longer
        else:
            syllables.append(mora[:-1] + {"a": "ah", "i": "ee", "u": "oo", "e": "eh", "o": "oh"}[vowel]
                             if vowel else mora)
        previous = vowel
    return "-".join(syllables)


def mora_sounds(word):
    sounds, previous = "", ""
    for mora in split_morae(word):
        if mora == "n":
            sounds += "ɴ"
        elif mora[-1] not in "aiueo":
            sounds += "ʔ" if mora != "-" else "ː"
        elif len(mora) == 1 and (mora == previous or (mora == "u" and previous == "o")):
            sounds += "ː"
        else:
            start, vowel = mora[:-1], mora[-1]
            sounds += MORA_STARTS.get(start, start) + ("ɯ" if vowel == "u" else vowel)
        previous = mora[-1]
    return sounds
