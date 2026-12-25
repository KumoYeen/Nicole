"""Shows your own lines in the bar at the right moment in a song. They are in "Song lines.txt".

Windows knows how far along the music is, so Spotify's servers aren't asked."""
import datetime
import re
import threading
import time
from pathlib import Path

from liked import alike, short_names, simplify
from spotify import card
from songvideo import SongVideo, length

FILE = Path(__file__).parent / "Song lines.txt"
GLITCH = re.compile(r"^(?:(wild) )?glitch(?: (\S+\.(?:png|jpe?g)))?:\s*", re.I)  # "wild glitch wa.png: (Wa) (Wa)+(Wa)" has two on one beat
EARLY = 0.8  # seconds; the bar needs a moment to open
STAY = 4  # seconds after the last word, unless the next line comes sooner
PICTURES = FILE.parent / "pictures"
HELP = """# Lines that show in the bar at a certain moment in a song. Write one per line, like this:
#   song | time | what to show
# For example (without the #):
#   Never Gonna Give You Up | 0:43 | here it comes
# If two songs have the same name, add the artist: DARE by Gorillaz | 1:05 | ...
# Spotify shows the time at the bottom while a song plays. 1:05.5 works too, for half a second later.
# The words scroll by one at a time. If they go too fast or too slow, say when the last word comes: 1:05-1:07.5
# Save this file and it works straight away.

"""


def read(text):
    """The lines in the file, as [(song, seconds, seconds of the last word or None, words)]."""
    lines = []
    for line in text.splitlines():
        parts = [part.strip() for part in line.split("|", 2)]
        if line.lstrip().startswith("#") or len(parts) < 3 or not parts[0] or not parts[2]:
            continue
        times = [seconds(part.strip()) for part in re.split("[-–]", parts[1])]
        if None in times or len(times) > 2 or times[-1] < times[0]:
            continue
        lines.append((parts[0], times[0], times[1] if len(times) == 2 else None, parts[2]))
    return lines


def seconds(clock):
    """1:05.5 as seconds, or None if it isn't a time."""
    found = re.fullmatch(r"(?:(\d+):)?(\d+):(\d+(?:[.,]\d+)?)", clock)
    return int(found[1] or 0) * 3600 + int(found[2]) * 60 + float(found[3].replace(",", ".")) if found else None


def pace(words, last=None):
    """When each word starts, in seconds after the first. last is when the last one does, if that's known."""
    starts, at = [], 0.0
    for word in words:
        starts.append(at)
        at += 0.1 + 0.18 * max(len(re.findall(r"[aeiouy]+", word.lower())), 1) + (0.2 if word[-1] in ",.;:!?…" else 0)
    if last and starts[-1]:
        starts = [start * last / starts[-1] for start in starts]
    return starts


def doubled(words, starts):
    """Also when the second word of each "(Wa)+(Wa)" starts: halfway to the next."""
    return sorted(starts + [(starts[i] + starts[i + 1]) / 2 for i, word in enumerate(words[:-1]) if ")+(" in word])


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
        self.manager, self.ends = Manager.request_async().get(), None

    def now(self):
        """(title, artist, seconds), or None if nothing plays."""
        for session in self.manager.get_sessions():
            app = session.source_app_user_model_id.lower()
            if not ("spotify" in app or "pythonw" in app) or int(session.get_playback_info().playback_status) != 4:  # 4 = playing
                continue
            song, line = session.try_get_media_properties_async().get(), session.get_timeline_properties()
            since = (datetime.datetime.now(datetime.timezone.utc) - line.last_updated_time).total_seconds()
            self.ends = line.end_time.total_seconds()
            return song.title, song.artist, line.position.total_seconds() + max(since, 0)
        return None


class SongLines:
    def __init__(self, music, overlay, player=None):
        self.music, self.overlay, self.player = music, overlay, player
        self.written, self.lines = None, []
        self.video, self.videos, self.stopped = SongVideo(overlay), [], None  # when the music was paused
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
                        mine = sorted((when, last or 0, words) for wanted, when, last, words in self.lines if is_song(wanted, title, artist))
                        self.videos = [(when, words[6:].strip()) for when, _, words in mine if words.lower().startswith("video:")]
                        mine = [line for line in mine if not line[2].lower().startswith("video:")]
                    self._play_video(at)
                    at += EARLY
                    if 0 < at - before < 4:  # more means you jumped ahead, less means you went back
                        for number, (when, last, words) in enumerate(mine):
                            if before < when <= at:
                                later = [other[0] for other in mine[number + 1:] if other[0] > when]
                                starts = pace([word.split(")+(")[0] for word in GLITCH.sub("", words).split()], last - when if last else None)
                                starts = doubled(GLITCH.sub("", words).split(), starts)
                                began = time.perf_counter() + when - (at - EARLY)
                                broken = GLITCH.match(words)
                                self._show(words, min(starts[-1] + STAY, later[0] - when + 0.5 if later else 60), [began + s for s in starts],
                                           (title, began + max((getattr(self.player, "ends", None) or 0) - when, starts[-1] + 0.3)) if broken else None)
                    before = at
                else:
                    self._play_video(None)
                time.sleep(0.15 if now and (mine or self.videos) or self.video.wanted else 0.3)  # a video can start right with the song
            except ImportError as error:
                print(f"   Song lines don't work here: {error}")
                return
            except Exception as error:  # nothing here is worth stopping for
                print(f"   Couldn't show a song line: {type(error).__name__}: {error}")
                self.player = None
                self.video.stop()
                time.sleep(10)
        self.video.close()

    def _play_video(self, at):
        """Keep the video in time with the song, which is this far along. None means that nothing plays."""
        now = time.perf_counter()
        if at is None:
            self.stopped = self.stopped or now
            if now - self.stopped < 4:
                self.video.pause()
            else:
                self.video.stop()
            return
        self.stopped = None
        for when, file in self.videos:
            if 0 <= at - when < length(file) - 0.7:  # it needs a moment to go away again
                return self.video.play(file, now - (at - when))
        self.video.stop()

    def _show(self, words, stay, times, glitch):
        """Only when the bar is free, or has a line or the song's name on it. She never cuts off an answer."""
        if (self.overlay.look or not self.overlay.jobs.empty()) and not self.overlay.casual:
            return
        style, words = GLITCH.match(words), GLITCH.sub("", words).replace(")+(", ") (")
        print(f"(Song line: {words})")
        if glitch:  # it falls apart into the next song, which is often from the same album
            track = next((s["track"] for s in self.music.liked.songs if s["track"]["name"] == glitch[0]), None)
            images = track and track["album"].get("images")
            if images:
                threading.Thread(target=self.overlay.cover, args=(card(track)[2],), daemon=True).start()
        self.overlay.show(words, seconds=stay, casual="line", words=times, glitch=glitch and (glitch[1], 1.8 if style[1] else 1, PICTURES / style[2] if style[2] else None))
