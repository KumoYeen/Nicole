"""Your own names for artists and songs, kept in "Artist names.txt" and "Song names.txt"."""
import re

import jojo
from liked import alike, simplify

HELP = """# Your own names for artists. Write one per line, like this:
#   what you say = the artist's name on Spotify
# For example (without the #):
#   Slim = Eminem
# Save this file and it works straight away.

"""


SONG_HELP = """# Your own names for songs. Write one per line, like this:
#   what you say = the song by the artist
# For example (without the #):
#   the dentist song = DARE by Gorillaz
# Save this file and it works straight away.

"""


class ArtistNames:
    HELP = HELP

    def __init__(self, file):
        self.file = file
        if not file.exists():
            file.write_text(self.HELP, encoding="utf-8")

    def _pairs(self):
        """(your name, artist) for each line. The file is read every time, so edits count at once."""
        try:
            lines = self.file.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        except OSError:
            return []
        pairs = [line.split("=", 1) for line in lines if "=" in line and not line.lstrip().startswith("#")]
        return [(mine.strip(), artist.strip()) for mine, artist in pairs if mine.strip() and artist.strip()]

    def artist(self, said):
        """The real artist for one of your names, or None."""
        best = max(self._pairs(), key=lambda pair: alike(simplify(said), simplify(pair[0])), default=None)
        return best[1] if best and alike(simplify(said), simplify(best[0])) >= 0.85 else None

    def spoken(self, artist):
        """What to call an artist out loud: your newest name for them, if there is one."""
        return next((mine for mine, real in reversed(self._pairs()) if simplify(real) == simplify(artist)), artist)

    def in_text(self, text):
        """Use your names in something she is about to say."""
        for real in sorted({real for _, real in self._pairs()}, key=len, reverse=True):
            mine = self.spoken(real)
            # Your name may contain the real one, so step over it where it's already used.
            # "The Eminem Show" is a title, so leave that alone too.
            text = re.sub(rf"(?<!\w)(?<!\bThe )(?:({re.escape(mine)})|{re.escape(real)})(?!\w)", lambda found: found[1] or mine, text)
        return text

    def notes(self):
        """What the language model should know about them."""
        names = {real: self.spoken(real) for _, real in self._pairs()}
        if not names:
            return ""
        return ("\n\nThe user has their own names for these artists. Always use the user's name for them: "
                + "; ".join(f"{mine} (really {real})" for real, mine in names.items()) + ".")

    def fill_in(self, request):
        """Swap your name for the real one in "(song) by (your name)"."""
        for split in reversed(list(re.finditer(r"\s+by\s+", request, re.I))):
            artist = self.artist(request[split.end():])
            if artist:
                return f"{request[:split.start()]} by {artist}"
        return request

    def add(self, mine, artist):
        """Remember a name. An artist can have several, but a name only means one artist."""
        def replaced(line):
            old = line.partition("=")[0]
            return "=" in line and not line.lstrip().startswith("#") and simplify(old) == simplify(mine)

        text = self.file.read_text(encoding="utf-8-sig") if self.file.exists() else self.HELP
        kept = [line for line in text.splitlines() if not replaced(line)]
        self.file.write_text("\n".join([*kept, f"{mine} = {artist}"]) + "\n", encoding="utf-8")


class SongNames(ArtistNames):
    HELP = SONG_HELP

    def song(self, said):
        """The (title, artist) you gave this name, or None."""
        real = self.artist(said) or self.artist(re.split(r"\s+by\s+", said, flags=re.I)[0])
        return tuple(real.rpartition(" by ")[::2]) if real and " by " in real else None

    def title(self, song):
        """What to call a song out loud: your newest name for it, or else its title."""
        real = f"{song['name']} by {song['artists'][0]['name']}"
        mine = self.spoken(real)
        return mine if mine != real else jojo.theme_of(song) or song["name"]


ARTIST = r"(?:artist|singer|rapper|band|group|musician|guy|person)"
THIS = rf"(?:(?:this|the|that|the current) {ARTIST}|him|her|them)"
NAME = r"(?:custom |own |new )?(?:nick ?name|name)"


GIVE = r"(?:set|make|have|give|add|use|change|save|put|create|assign)(?: up)?"
LINK = r"[,.?!]? (?:to be|to|as|called|of|is|it's|and call it|(?:and )?(?:have|let) it be|(?:and )?make it)[, ]+"
HELP_NAMING = 'Try it like this: "call the song", then its title, then your name for it. Or play it, and say "call this song", and your name.'


def about_naming(text):
    """Whether it is about custom names, even if the rest wasn't understood."""
    return bool(re.match(rf"{GIVE} (?!me\b).*\b(?:custom |nick ?)name\b", tidy(text), re.I))


def named(text):
    """Split "give a custom name to Y as X" and the like. Returns the possible (Y, X) pairs, the likeliest first."""
    for pattern in (rf"{GIVE} (?:a |an |the |my )?{NAME} (?:for|of|to|on) (?P<rest>.+)",
                    rf"{GIVE} (?P<song>.+?)(?:'s|s'|’s)? (?:a |an |the |my )?{NAME}(?:{LINK}|[, ]+)(?P<mine>.+)"):
        if found := re.fullmatch(pattern, text, re.I):
            parts = found.groupdict()
            if "rest" not in parts:
                return [(parts["song"], parts["mine"])]
            rest = parts["rest"]
            pairs = [(rest[:link.start()], rest[link.end():]) for link in re.finditer(LINK, rest, re.I)]
            # "as" and "called" are seldom part of a title, but "to" and "of" often are.
            return sorted((p for p in pairs if p[0] and p[1]), key=lambda p: not re.match(r"[,.?!]? (?:as|called|to be|and call it|(?:and )?(?:have|let) it be|(?:and )?make it)\b", rest[len(p[0]):], re.I))
    return []


SONG = r"(?:song|track|one|tune)"


def tidy(text):
    text = re.sub(r"[.!?]+$", "", text.strip())
    text = re.sub(r"^(?:(?:hey|okay|ok|please|can you|could you|will you|from now on|i want you to|i want to|i'd like you to|let's)[, ]+)+", "", text, flags=re.I)
    return re.sub(r"[, ]+(?:please|from now on|instead)$", "", text, flags=re.I)


def wants_song_name(text, is_song=lambda title: False):
    """Understand "call this song X", "when I say X, I mean the song Y", "Y is short for X" and so on.

    Returns (name, song or None), or None. No song means the one that's playing. is_song tells whether you know one by that title."""
    text = tidy(text)
    this, the = rf"(?:this|that|the current)(?: {SONG})?", rf"the {SONG} "

    def result(mine, song=None):
        return (mine.strip(' ",'), song.strip(' ",') if song else None) if mine.strip(' ",') else None

    if found := re.fullmatch(rf"(?:call|name|nickname|rename|refer to) (?:this|that|the current) {SONG},? (?:as |to )?(.+)", text, re.I):
        return result(found[1])
    if found := re.fullmatch(rf"(?:when|if) I say,? (.+?),? (?:I (?:mean|meant|am talking about)|play),? (?:(this|that)(?: {SONG})?|({the})?(.+))", text, re.I):
        if found[2]:
            return result(found[1]) if re.search(rf"{SONG}$", text, re.I) else None
        return result(found[1], found[4]) if found[3] or is_song(found[4]) else None
    pairs = named(text)
    if pairs:
        if any(re.fullmatch(rf"(?:this|that|the current) {SONG}", y, re.I) for y, _ in pairs):
            return result(next(x for y, x in pairs if re.fullmatch(rf"(?:this|that|the current) {SONG}", y, re.I)))
        if re.match(the, pairs[0][0], re.I):
            pairs = [(re.sub(f"^{the}", "", y, flags=re.I), x) for y, x in pairs]
            title, mine = next((p for how in ("exactly", "nearly") for p in pairs if is_song(p[0]) == how), pairs[0])
            return result(mine, title)
        return None
    if found := re.fullmatch(rf"(?:nickname|rename|refer to) {the}(.+?) (?:as|to) (.+)", text, re.I):
        return result(found[2], found[1])
    short = r"(?:stands for|is short for|is an abbreviation (?:of|for))"
    if found := re.fullmatch(rf"(?:this|that) {SONG} {short} (.+)", text, re.I):
        return result(found[1])
    if found := re.fullmatch(rf"({the})?(.+?) {short} (.+)", text, re.I):
        if found[1] or is_song(found[2]) and not re.match(r"(what|who|which|does|do)\b", found[2], re.I):
            return result(found[3], found[2])
    if found := re.fullmatch(rf"call ({the})?(.+)", text, re.I):
        words = found[2].split()
        splits = [(" ".join(words[:i]), " ".join(words[i:])) for i in range(len(words) - 1, 0, -1)
                  if is_song(" ".join(words[:i])) and (found[1] or i > 1 or len(words[0]) > 3)]
        if splits:  # a title that fits exactly beats one that is only close
            title, mine = next((s for s in splits if is_song(s[0]) == "exactly"), splits[0])
            return result(mine, title)
    return None


def wants_name(text, artists=()):
    """Understand "call this artist X", "when I say X, I mean Y", "set a custom name for Y to X" and so on.

    Returns (name, artist or None), or None. No artist means the one that's playing. artists are ones you know, to tell
    where the artist ends in "call Y X"."""
    text = tidy(text)

    def result(mine, artist=None):
        mine, artist = mine.strip(' ",'), (artist or "").strip(' ",')
        if re.fullmatch(THIS, artist, re.I):
            artist = ""
        return (mine, re.sub(rf"^the {ARTIST} ", "", artist, flags=re.I) or None) if mine else None

    if found := re.search(rf"\b(?:when|if) I say,? (.+?),? I (?:mean|meant|am talking about),? (.+)", text, re.I):
        return result(found[1], found[2])
    pairs = named(text)
    if pairs:
        known = [p for p in pairs if any(alike(simplify(p[0]), simplify(a)) >= 0.86 for a in artists)]
        artist, mine = (known or pairs)[0]
        return result(mine, artist)
    if found := re.fullmatch(rf"(?:refer to|nickname|rename|name) (.+?) (?:as|to) (.+)", text, re.I):
        return result(found[2], found[1])
    if found := re.fullmatch(rf"call (?:the {ARTIST} )?(.+)", text, re.I):
        words = found[1].split()
        for i in range(len(words) - 1, 0, -1):
            said = simplify(" ".join(words[:i]))
            if any(alike(said, simplify(artist)) >= 0.86 for artist in artists):
                return result(" ".join(words[i:]), " ".join(words[:i]))
    if found := re.search(rf"\bcall {THIS},? (.+)", text, re.I):
        return result(found[1])
    return None
