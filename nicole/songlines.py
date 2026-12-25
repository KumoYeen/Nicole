"""Shows your own lines in the bar at the right moment in a song. They are in "Song lines.txt".

Windows knows how far along the music is, so Spotify's servers aren't asked."""
import datetime
import re
import threading
import time
from pathlib import Path

from liked import alike, short_names, simplify

FILE = Path(__file__).parent / "Song lines.txt"
EARLY = 0.3  # seconds; the bar needs a moment to open
STAY = 5  # seconds, unless the next line comes sooner
HELP = """# Lines that show in the bar at a certain moment in a song. Write one per line, like this:
#   song | time | what to show
# For example (without the #):
#   Never Gonna Give You Up | 0:43 | here it comes
# If two songs have the same name, add the artist: DARE by Gorillaz | 1:05 | ...
# Spotify shows the time at the bottom while a song plays. 1:05.5 works too, for half a second later.
# Save this file and it works straight away.

"""


def read(text):
    """The lines in the file, as [(song, artist, seconds, words)]."""
    lines = []
    for line in text.splitlines():
        parts = [part.strip() for part in line.split("|", 2)]
        if line.lstrip().startswith("#") or len(parts) < 3 or not parts[0] or not parts[2]:
            continue
        clock = re.fullmatch(r"(?:(\d+):)?(\d+):(\d+(?:[.,]\d+)?)", parts[1])
        if not clock:
            continue
        seconds = int(clock[1] or 0) * 3600 + int(clock[2]) * 60 + float(clock[3].replace(",", "."))
        lines.append((parts[0], seconds, parts[2]))
    return lines


def is_song(wanted, title, artist):
    """Whether "DARE" or "DARE by Gorillaz" is the song that's on."""
    names = {simplify(title), *short_names(title)}
    if max(alike(simplify(wanted), name) for name in names) >= 0.9:
        return True
    name, by, singer = wanted.rpartition(" by ")
    return bool(by) and max(alike(simplify(name), n) for n in names) >= 0.9 and simplify(singer) in simplify(artist)


class Player:
    """What Spotify or her YouTube Music window is playing, according to Windows."""

    def __init__(self):
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager
        self.manager = Manager.request_async().get()

    def now(self):
        """(title, artist, seconds), or None if nothing plays."""
        for session in self.manager.get_sessions():
            app = session.source_app_user_model_id.lower()
            if not ("spotify" in app or "pythonw" in app) or int(session.get_playback_info().playback_status) != 4:  # 4 = playing
                continue
            song, line = session.try_get_media_properties_async().get(), session.get_timeline_properties()
            since = (datetime.datetime.now(datetime.timezone.utc) - line.last_updated_time).total_seconds()
            return song.title, song.artist, line.position.total_seconds() + max(since, 0)
        return None


class SongLines:
    def __init__(self, music, overlay, player=None):
        self.music, self.overlay, self.player = music, overlay, player
        self.written, self.lines = None, []
        try:
            if not FILE.exists():
                FILE.write_text(HELP, encoding="utf-8")
        except OSError as error:
            print(f"   Couldn't make {FILE.name}: {error}")
        threading.Thread(target=self._run, daemon=True).start()

    def _load(self):
        """Read the file again when it was saved."""
        written = FILE.stat().st_mtime if FILE.exists() else None
        if written != self.written:
            self.written = written
            self.lines = read(FILE.read_text(encoding="utf-8-sig", errors="replace")) if written else []

    def _run(self):
        song, mine, before = None, [], 0.0
        while not self.music.replaced:
            try:
                self._load()
                if not self.lines:
                    time.sleep(2)
                    continue
                self.player = self.player or Player()
                now = self.player.now()
                if now:
                    title, artist, at = now
                    if song != (title, artist, self.written):
                        if not song or song[:2] != (title, artist):
                            before = -1.0 if at < 3 else at  # a line at 0:00 counts too
                        song = title, artist, self.written
                        mine = sorted((when, words) for wanted, when, words in self.lines if is_song(wanted, title, artist))
                    at += EARLY
                    if 0 < at - before < 4:  # more means you jumped ahead, less means you went back
                        for number, (when, words) in enumerate(mine):
                            if before < when <= at:
                                later = [w for w, _ in mine[number + 1:] if w > when]
                                self._show(words, min(max(STAY, len(words) / 14), later[0] - when + 0.5 if later else 60))
                    before = at
                time.sleep(0.15 if now and mine else 1)
            except ImportError as error:
                print(f"   Song lines don't work here: {error}")
                return
            except Exception as error:  # nothing here is worth stopping for
                print(f"   Couldn't show a song line: {type(error).__name__}: {error}")
                self.player = None
                time.sleep(10)

    def _show(self, words, seconds):
        """Only when the bar is free, or has a line or the song's name on it. She never cuts off an answer."""
        if (self.overlay.look or not self.overlay.jobs.empty()) and not self.overlay.casual:
            return
        print(f"(Song line: {words})")
        self.overlay.show(words, seconds=seconds, casual="line")
