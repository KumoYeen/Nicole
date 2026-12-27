"""Shows the new song in the bar when the music goes on to another one.

It reads the title of Spotify's window, because asking Spotify all the time would make it block her."""
import ctypes
import threading
import time
from ctypes import wintypes

import requests

from liked import alike, simplify
from spotify import Spotify, SpotifyError, shown
from youtube import as_song

SHOW = True  # False = never show it
SECONDS = 5  # how long it stays
CHECK_EVERY = 1.0

user32 = ctypes.WinDLL("user32")
user32.GetWindowTextW.argtypes = user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
EachWindow = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def words(function, window):
    text = ctypes.create_unicode_buffer(500)
    function(window, text, 500)
    return text.value


class SpotifyWindow:
    def __init__(self):
        self.window, self.looked = None, 0.0

    def _find(self):
        import psutil
        found = []

        def each(window, _):
            if words(user32.GetClassNameW, window).startswith("Chrome_WidgetWin") and words(user32.GetWindowTextW, window):
                process = wintypes.DWORD()
                user32.GetWindowThreadProcessId(window, ctypes.byref(process))
                try:
                    if psutil.Process(process.value).name().lower() == "spotify.exe":
                        found.append(window)
                except psutil.Error:
                    pass
            return True
        user32.EnumWindows(EachWindow(each), 0)
        return found[0] if found else None

    def song(self):
        """(title, artist) of what Spotify is playing on this PC, or None. It only says so while it plays."""
        text = words(user32.GetWindowTextW, self.window) if self.window else ""
        if not text:
            if time.monotonic() - self.looked < 5:
                return None
            self.looked, self.window = time.monotonic(), self._find()
            text = words(user32.GetWindowTextW, self.window) if self.window else ""
        artist, dash, title = text.partition(" - ")
        return (title, artist) if dash else None


class NowPlaying:
    def __init__(self, music, overlay, window=None):
        self.music, self.overlay, self.window = music, overlay, window or SpotifyWindow()
        self.seen = {}  # the last song in each place
        if SHOW:
            threading.Thread(target=self._run, daemon=True).start()

    def _playing(self):
        """What is playing in each place, as {place: song}."""
        songs = {"spotify": self.window.song()}
        state = self.music.player.state() if self.music.player.open else {}
        if state.get("playing") and state.get("title") and not state.get("advert"):
            songs["youtube"] = (state["id"], state["title"], state.get("artist") or "YouTube", state.get("art") or "")
        return {place: song for place, song in songs.items() if song}

    def _run(self):
        self.seen, before = self._playing(), {}  # what was already on is no news
        while not self.music.replaced:
            time.sleep(0.05 if self._after_line() else CHECK_EVERY)
            try:
                now, line = self._playing(), self._after_line()
                for place, song in now.items():
                    # Only once it has settled, so skipping five songs shows the last one, and only while the bar is free.
                    # A song line makes way at once, so the end of one song runs into the next.
                    if song != self.seen.get(place) and (line or song == before.get(place) and not self.overlay.look):
                        self.seen[place] = song
                        self._show(place, song)
                before = now
            except Exception as error:  # nothing here is worth stopping for
                print(f"   Couldn't show the new song: {type(error).__name__}: {error}")
                time.sleep(10)

    def _after_line(self):
        """Whether a song line is in the bar now."""
        return self.overlay.casual == "line" and bool(self.overlay.look) and self.overlay.jobs.empty()

    def _show(self, place, found):
        if place == "youtube":
            video, title, artist, art = found
            song = as_song({"title": title, "artists": [{"name": artist}], "videoId": video, "thumbnails": [{"url": art}] if art else []})
        else:
            song = self._spotify_song(*found)
        if self._was_shown(song) or self.music.replaced:
            return
        title, artists, art = shown(song)
        print(f"(Now playing: {title} by {artists})")
        self.overlay.show(title, f"Now playing · {artists}", art, seconds=SECONDS, casual=True)

    def _was_shown(self, song):
        """Whether she has just shown it herself, because you asked for it."""
        last, self.music.last_shown = self.music.last_shown, None
        return bool(last) and (last["uri"] == song["uri"] or alike(simplify(last["name"]), simplify(song["name"])) >= 0.8)

    def _spotify_song(self, title, artist):
        """The whole song, for its cover. Your likes are on this PC; for others, Spotify is asked once."""
        for liked in self.music.liked.songs:
            track = liked["track"]
            if track["name"] == title and track["artists"][0]["name"] in artist:
                return track
        try:
            song = Spotify.current_song(self.music)
            if song and song.get("artists") and alike(simplify(song["name"]), simplify(title)) >= 0.8:
                return song
        except (SpotifyError, requests.RequestException):
            pass  # then without a cover
        return {"name": title, "uri": "", "artists": [{"name": artist}], "album": {}}
