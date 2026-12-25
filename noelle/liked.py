"""Finds a requested song among your liked songs, so similar names don't get in the way."""
import functools
import json
import re
import time
import unicodedata
from difflib import SequenceMatcher

import pronounce

TITLE_MATCH, ARTIST_MATCH, GUESS_MATCH = 0.86, 0.7, 0.66
SOUND_MATCH, SOUND_MATCH_ARTIST = 0.93, 0.8  # how alike they must be; speech recognition misspells names


@functools.lru_cache(20000)
def simplify(text):
    text = unicodedata.normalize("NFKD", text.casefold().replace("&", " and "))
    text = "".join(c for c in text if not unicodedata.combining(c)).replace("'", "").replace("’", "")
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]|_", " ", text)).strip()


def alike(a, b):
    return SequenceMatcher(None, a, b, autojunk=False).ratio() if a and b else 0.0


def spellings(title):
    """The ways a title may be asked for, including how Japanese and Korean titles sound."""
    names = {simplify(title), simplify(pronounce.clean_title(title))}
    names |= {simplify(part) for part in re.findall(r"[(\[]([^)\]]{4,})[)\]]", title)
              if not re.match(r"(feat|ft|with|from|remaster|live)\b", part, re.I)}
    if re.search(r"[\u3040-\u30ff]", title):
        names.add(simplify(pronounce.japanese_letters(title)))
    elif re.search(r"[\uac00-\ud7a3]", title):
        from korean_romanizer.romanizer import Romanizer
        names.add(simplify(Romanizer(title).romanize()))
    return sorted(names - {""})


def join_letters(title):
    """Write "C.R.E.A.M." as "CREAM"."""
    return re.sub(r"\b\w(?:\.\w)+\b\.?", lambda found: found[0].replace(".", ""), title)


@functools.lru_cache(5000)
def short_names(title):
    """A title without what's in brackets or behind a dash: "keep me going (BIRDBRAIN)" is asked for as "keep me going"."""
    plain = re.sub(r"\s*[(\[][^)\]]*[)\]]", "", title)
    short = re.split(r"\s[-–—:]\s|:\s", plain)[0]
    return sorted({simplify(plain), simplify(short), simplify(join_letters(title)), simplify(join_letters(short))} - {"", simplify(title)})


SAME = {"too": "2", "two": "2", "to": "2", "for": "4", "four": "4", "one": "1", "won": "1", "three": "3", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10", "you": "u", "with": "of",
        "your": "ur", "are": "r", "n": "and", "luv": "love", "pt": "part", "wld": "would", "thru": "through", "theyre": "their", "cuz": "because",
        "nite": "night", "tho": "though", "lil": "little"}


@functools.lru_cache(20000)
def by_ear(text):
    """Write a name the way it sounds, to compare "wait for you" with "WAIT FOR U"."""
    return " ".join(SAME.get(w, w) for w in simplify(text).split() if w not in ("the", "a"))


@functools.lru_cache(20000)
def numbers(text):
    return sorted(re.findall(r"\d+", by_ear(text)))


@functools.lru_cache(1)
def _speller():
    try:
        from kokoro_onnx.tokenizer import Tokenizer  # her voice comes with it
        return Tokenizer()
    except Exception as error:
        print(f"   Can't compare names by sound: {type(error).__name__}: {error}")
        return None


@functools.lru_cache(20000)
def sounds(text):
    """How a name is pronounced, without the differences that are hard to hear: "there" and "DARE" come out the same."""
    try:
        said = _speller().phonemize(text.lower().replace("’", "'"), "en-us") if _speller() and re.search("[a-z0-9]", simplify(text)) else ""
    except Exception:  # some other alphabet
        return ""
    for sound, similar in (("eɪɚ", "ɛɹ"), ("eɪɹ", "ɛɹ"), ("ɚ", "əɹ"), ("ɜ", "ə"), ("ð", "d"), ("θ", "t"), ("ɾ", "t"), ("ᵻ", "ɪ"), ("ɐ", "ə"), ("ʌ", "ə")):
        said = said.replace(sound, similar)
    return re.sub(r"[ˈˌː\s]|[^\w]", "", said)


def spells_out(said, title):
    """Whether said is a title with its abbreviations in full: "cash rules everything around me" for "C.R.E.A.M."."""
    words, parts = simplify(said).split(), re.findall(r"[\w']+", join_letters(re.split(r"\s*[(\[]|\s[-–—]\s", title)[0]))
    dotted, used = {simplify(p) for p in re.findall(r"\b\w(?:\.\w)+\b", title)}, False
    dotted = {p.replace(" ", "") for p in dotted}
    at = 0
    for part in parts:
        plain = simplify(part).replace(" ", "")
        if at < len(words) and (plain == words[at] or by_ear(plain) == by_ear(words[at]) != ""):
            at += 1
            continue
        short = plain in dotted or part.isupper() or not re.search("[aeiou]", plain)
        if not short or len(plain) < (2 if len(parts) > 1 else 3 if plain in dotted else 4) or [w[0] for w in words[at:at + len(plain)]] != list(plain):
            return False
        at, used = at + len(plain), True
    return used and at == len(words)


def liked_entry(track):
    """What to remember about a liked song."""
    album = track["album"]
    return {
        "names": spellings(track["name"]), "singers": [simplify(a["name"]) for a in track["artists"]],
        "track": {"name": track["name"], "uri": track["uri"],
                  "artists": [{"name": a["name"]} for a in track["artists"]],
                  "album": {**{k: album.get(k) for k in ("name", "uri", "images")},
                            "total_tracks": album.get("total_tracks") or 1,
                            "artists": [{"name": a["name"]} for a in album.get("artists", [])]}}}


class LikedSongs:
    CHECK_EVERY = 1500  # seconds; also holds across restarts, because Spotify limits how much an app may ask

    def __init__(self, file):
        self.file = file
        self.songs = json.loads(file.read_text(encoding="utf-8")) if file.exists() else []
        self.info_file = file.with_name(file.stem + " info.json")  # how many Spotify said there are, and when
        self.info = json.loads(self.info_file.read_text()) if self.songs and self.info_file.exists() else {}

    def refresh(self, get_page):
        """Bring the list up to date, newest first. get_page(offset) returns one page from Spotify."""
        if 0 <= time.time() - self.info.get("at", 0) < self.CHECK_EVERY:
            return
        known = {s["track"]["uri"] for s in self.songs}
        songs, offset = [], 0
        while True:
            page = get_page(offset)
            for entry in page["items"]:
                track = entry.get("track") or entry.get("item")
                if not track or not track.get("uri") or not track.get("album"):
                    continue
                if track["uri"] in known and self.info and len(songs) == page["total"] - self.info["total"]:
                    songs += self.songs  # the rest is the same as last time
                    return self._save(songs, page["total"])
                songs.append(liked_entry(track))
            offset += len(page["items"])
            if not page["items"] or not page.get("next"):
                break
        self._save(songs, page["total"])

    def _save(self, songs, total):
        self.songs = songs
        self.info = {"total": total, "at": time.time()}
        self.file.write_text(json.dumps(songs, ensure_ascii=False), encoding="utf-8")
        self.info_file.write_text(json.dumps(self.info))

    def add(self, track):
        """Count a song as liked straight away, before the next refresh."""
        if track.get("album") and not self.has(track):
            at = self.info.get("at", 0)
            self._save([liked_entry(track), *self.songs], self.info.get("total", len(self.songs)) + 1)
            self.info["at"] = at

    def has(self, track):
        return any(s["track"]["uri"] == track["uri"] for s in self.songs)

    def find(self, name, artist="", by_sound=True):
        """The liked song that was most likely meant, or None. Newer likes win ties."""
        ways = ways_to_read(name, artist)
        return (best_match(ways, ((s["names"], s["singers"], s["track"]) for s in self.songs))[0]
                or best_match(ways, ((short_names(s["track"]["name"]), s["singers"], s["track"]) for s in self.songs))[0]
                or self._abbreviated(ways) or (self._sounds_like(ways) if by_sound else None))

    def _sounds_like(self, ways):
        """The liked song that sounds the same as what was heard. With the artist named, it only has to come close."""
        best, best_score = None, 0
        for title, singer in ways:
            heard = sounds(re.sub(r"\btheyre\b", "their", title))
            if len(heard) < 3:
                continue
            for song in self.songs:
                if singer and max((alike(singer, s) for s in song["singers"]), default=0) < ARTIST_MATCH:
                    continue
                for name in (song["track"]["name"], *short_names(song["track"]["name"])):
                    score, real = alike(heard, sounds(name)), sounds(name)
                    if singer and len(heard) == len(real) <= 4 and (heard[0], heard[-1]) == (real[0], real[-1]):
                        score = max(score, SOUND_MATCH_ARTIST)  # "dear" for "DARE": only the vowel is off
                    if score >= (SOUND_MATCH_ARTIST if singer else SOUND_MATCH) and score > best_score and numbers(title) == numbers(name):
                        best, best_score = song["track"], score
        return best

    def _abbreviated(self, ways):
        """The liked song whose title is short for what was said."""
        for title, singer in ways:
            sounds = by_ear(title)
            for song in self.songs:
                if singer and max((alike(singer, s) for s in song["singers"]), default=0) < ARTIST_MATCH:
                    continue
                if spells_out(title, song["track"]["name"]):
                    return song["track"]
                if len(sounds) >= 6 and any(alike(sounds, by_ear(n)) >= 0.92 and numbers(title) == numbers(n)
                                            for n in [song["track"]["name"], *short_names(song["track"]["name"])]):
                    return song["track"]
        return None

    def guess(self, name, artist=""):
        """The liked song that sounds most like it, or None. For when nothing else has that name."""
        best, best_score = None, GUESS_MATCH
        for title, singer in ways_to_read(name, artist):
            title = by_ear(title)
            if len(title) < 6:
                continue  # too short to tell
            for song in self.songs:
                if singer and max((alike(singer, s) for s in song["singers"]), default=0) < ARTIST_MATCH:
                    continue
                score = max(alike(title, by_ear(n)) for n in [simplify(song["track"]["name"]), *short_names(song["track"]["name"])])
                if score > best_score:
                    best, best_score = song["track"], score
        return best

    def by_artist(self, name):
        """Your liked songs by an artist."""
        return [s["track"] for s in self.songs if any(alike(simplify(name), singer) >= TITLE_MATCH for singer in s["singers"])]

    def find_album(self, name, artist=""):
        """Like find, for the albums your liked songs are on. Returns (album, score)."""
        albums = {}
        for song in self.songs:
            album = song["track"]["album"]
            if album.get("total_tracks", 1) > 1:  # not singles
                albums.setdefault(album["uri"], album)
        return best_match(ways_to_read(name, artist), map(album_entry, albums.values()))


def ways_to_read(name, artist=""):
    """The (title, artist) pairs a request could mean. "Stand by Me by Ben E. King" has two places to split."""
    ways = [(simplify(name), simplify(artist))]
    if not artist:
        words = name.split()
        ways += [(simplify(" ".join(words[:i])), simplify(" ".join(words[i + 1:])))
                 for i, word in enumerate(words) if word.lower() == "by" and 0 < i < len(words) - 1]
    return ways


def album_entry(album):
    names = [simplify(album["name"]), simplify(pronounce.clean_title(album["name"]))]
    return names, [simplify(a["name"]) for a in album.get("artists") or []], album


def track_entry(track):
    return spellings(track["name"]), [simplify(a["name"]) for a in track["artists"]], track


def best_match(ways, entries):
    """entries are (names, singers, item). Returns (item, score), or (None, 0) if nothing is close. First wins ties."""
    best, best_score = None, 0.0
    for names, singers, item in entries:
        for title, singer in ways:
            title_score, name = max(((alike(title, n), n) for n in names), default=(0, ""))
            if title_score < TITLE_MATCH:
                continue
            if title_score < 1 and numbers(title) and numbers(name) and numbers(title) != numbers(name):
                continue  # "act 1" is not "act 2"
            # A named artist has to fit, so asking for someone else's version still works.
            singer_score = max((alike(singer, s) for s in singers), default=0) if singer else 0
            if singer and singer_score < ARTIST_MATCH:
                continue
            if title_score + singer_score > best_score:
                best, best_score = item, title_score + singer_score
    return best, best_score
