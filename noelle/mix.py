"""After a song she goes on with songs like it, instead of with the rest of its album.

Spotify only adds its own similar songs after the last song of an album or playlist, never after a song on its own. So she keeps
two private playlists that take turns, with nothing but the song you asked for."""
import json
import re
from pathlib import Path

from liked import short_names, simplify
from pronounce import clean_title

NAMES = "Noelle's mix", "Noelle's mix 2"
ABOUT = "The song you asked Noelle for. Spotify goes on with songs like it."
SONG_LINES = Path(__file__).parent / "Song lines.txt"
HELP = """# Songs that go on with their album, instead of with songs like them. Write one per line, like this:
#   DARE by Gorillaz
# Save this file and it works straight away.

"""
WITH_ALBUM = re.compile(r"[, ]+(?:with|and|in|on|from|inside) (?:the|it'?s|it’s|their|his|her) (?:whole |full |rest of the |entire )?album$", re.I)


def split_album(name, artist=""):
    """Take "with the album" off a request. Returns (name, artist, whether it was there)."""
    short, by = WITH_ALBUM.sub("", name), WITH_ALBUM.sub("", artist)
    return short, by, (short, by) != (name, artist)


def is_meant(line, song):
    """Whether a line such as "DARE by Gorillaz" is this song."""
    titles = {simplify(song["name"]), simplify(clean_title(song["name"])), *short_names(song["name"])}
    name, by, singer = line.rpartition(" by ")
    singers = {simplify(a["name"]) for a in song.get("artists", [])}
    return simplify(line) in titles or bool(by) and simplify(name) in titles and simplify(singer) in singers


class Mix:
    def __init__(self, folder):
        self.file, self.kept = folder / "mix.json", folder / "Album songs.txt"

    def _saved(self):
        try:
            return json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    @property
    def playlists(self):
        """The ids of her two playlists, or None for one that isn't made yet."""
        return self._saved().get("playlists") or [None, None]

    @property
    def last(self):
        """Which of the two was used last: 0 or 1."""
        return self._saved().get("last", 1)

    def save(self, playlists, last):
        self.file.write_text(json.dumps({"playlists": playlists, "last": last}), encoding="utf-8")

    def _lines(self):
        try:
            lines = self.kept.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        except OSError:
            return []
        return [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]

    def keeps_album(self, song):
        """Whether this song goes on with its album: you said so, or it breaks up into the next one ("glitch" in "Song lines.txt")."""
        try:
            written = [line.split("|", 2) for line in SONG_LINES.read_text(encoding="utf-8-sig", errors="replace").splitlines()
                       if not line.lstrip().startswith("#")]
        except OSError:
            written = []
        glitches = [parts[0].strip() for parts in written if len(parts) == 3 and re.match(r"\s*(wild )?glitch\b", parts[2], re.I)]
        return any(is_meant(line, song) for line in self._lines() + glitches)

    def keep_album(self, song, keep=True):
        lines = [line for line in self._lines() if not is_meant(line, song)]
        if keep:
            lines.append(f"{clean_title(song['name'])} by {song['artists'][0]['name']}")
        self.kept.write_text(HELP + "".join(line + "\n" for line in lines), encoding="utf-8")
