"""Plays what isn't on Spotify on YouTube Music, in a small window of its own. No Google account is needed."""
import json
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import requests

import jojo
from liked import LikedSongs, alike, best_match, liked_entry, short_names, simplify, track_entry, ways_to_read
from mix import split_album
from spotify import Spotify, SpotifyError, Waiting, describe

ASKED = re.compile(r"(?:^|[, ]+)(?:on|from|in|using|with) (?:you ?tube|yt)(?: music)?$", re.I)
KIND = {"track": "songs", "song": "songs", "album": "albums", "artist": "artists", "playlist": "playlists"}


class Player:
    """The YouTube Music window."""

    def __init__(self, data_folder):
        self.storage = data_folder / "youtube music"
        self.window, self.lock = None, threading.Lock()
        self.volume = None  # kept from song to song, because the page forgets it

    @property
    def open(self):
        return self.window is not None and self.window.poll() is None

    def _ask(self, **ask):
        with self.lock:
            if not self.open:
                if "open" not in ask:
                    return None
                self.window = subprocess.Popen(
                    [sys.executable, str(Path(__file__).with_name("youtube_player.py")), str(self.storage)], stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                self.window.stdin.write(json.dumps(ask) + "\n")
                self.window.stdin.flush()
                return json.loads(self.window.stdout.readline() or "null")
            except (OSError, ValueError):  # the window was closed just now
                return None

    def play(self, address):
        self._ask(open=address)

    def do(self, action, volume=0):
        if action == "volume":
            self.volume = volume
        return self._ask(do=action, volume=volume)

    def show(self):
        if self.open:
            self._ask(show=True)
        else:
            self._ask(open="", show=True)

    def state(self):
        state = self._ask()
        return state if isinstance(state, dict) and state.get("ready") else {}

    def liked(self):
        """Everything in the user's likes there, newest first, or None if it can't be read, such as when signed out."""
        for _ in range(120):
            answer = self._ask(liked=True)
            if not isinstance(answer, dict) or answer.get("signed_in") is False or answer.get("error"):
                return None
            if "songs" in answer:
                return answer["songs"]
            time.sleep(0.5)
        return None

    def like(self):
        """Press the like button there. Returns "liked", "signed out" or "failed"."""
        answer = self._ask(like="press")
        for _ in range(10):
            if not isinstance(answer, dict) or answer.get("signed_in") is False or answer.get("liked"):
                break
            time.sleep(0.3)
            answer = self._ask(like="check")
        answer = answer if isinstance(answer, dict) else {}
        return "signed out" if answer.get("signed_in") is False else "liked" if answer.get("liked") else "failed"

    def close(self):
        if self.open:
            self.window.stdin.close()


def picture(found):
    return {"images": [{"url": t["url"]} for t in found.get("thumbnails") or []][-2:]}


def as_song(found):
    """A YouTube Music search result, written the way Spotify writes songs."""
    title, artists = found.get("title") or found.get("artist") or "", found.get("artists") or []
    if found.get("resultType") == "video" and " - " in title:  # uploads are often called "Artist - Song"
        artist, _, title = title.partition(" - ")
        artists = [{"name": artist.strip()}]
    title = re.sub(r"\s*[(\[](?:official|lyrics?|audio|visuali[sz]er|music video|hd|hq|4k)[^)\]]*[)\]]", "", title, flags=re.I).strip()
    return {"name": title, "uri": "youtube:" + (found.get("videoId") or found.get("browseId") or ""),
            "artists": [{"name": a["name"]} for a in artists if a.get("name")] or [{"name": found.get("author") or "YouTube"}],
            "album": {"name": (found.get("album") or {}).get("name", ""), **picture(found)}}


class Music(Spotify):
    """Spotify, with YouTube Music for what Spotify doesn't have or won't look up right now."""

    def __init__(self, token_file):
        super().__init__(token_file)
        self.player = Player(token_file.parent)
        self.on_youtube = False  # whether YouTube Music was the last to start
        self.last_shown = None  # the song she showed last, so it isn't shown twice
        self.replaced = False  # set after an update, when another one has taken over
        self.only_youtube = False  # set when a request says "on YouTube"
        self.before_playing = lambda: None  # pauses the audiobook, which this class knows nothing about
        self.youtube_liked = LikedSongs(token_file.parent / "youtube liked.json")
        self._searcher = None
        self._showing = None  # the last real song there, to show during adverts

    def take_over(self, old):
        """Go on where the one from before an update was, with the same window."""
        self.player.window, self.player.lock, self.player.volume = old.player.window, old.player.lock, old.player.volume
        self.on_youtube, self._showing, self.searches = old.on_youtube, old._showing, old.searches

    # ---- your likes there ----

    def refresh_liked(self):
        try:
            super().refresh_liked()
        finally:
            self.refresh_youtube_liked()

    def refresh_youtube_liked(self):
        """Bring the list of likes there up to date. That only works while its window is open."""
        likes = self.youtube_liked
        if not self.player.open or 0 <= time.time() - likes.info.get("at", 0) < likes.CHECK_EVERY:
            return
        songs = self.player.liked()
        if songs:
            likes._save([liked_entry(as_song(song)) for song in songs], len(songs))
            print(f"(Loaded {len(songs)} YouTube Music likes.)")

    def known_artists(self):
        return super().known_artists() | {a["name"] for s in self.youtube_liked.songs for a in s["track"]["artists"]}

    def knows_song(self, title):
        """Whether one of your likes has this title: "exactly", "nearly" or None."""
        song = self.liked.find(title) or self.youtube_liked.find(title)
        if not song:
            return None
        return "exactly" if simplify(title) in {simplify(song["name"]), *short_names(song["name"])} else "nearly"

    def name_song(self, mine, title):
        """Remember your own name for a song, or for the one that's playing. Returns the song."""
        if title:
            title = self.names.fill_in(title)
            song = self.liked.find(title) or self.youtube_liked.find(title)
            if not song:
                try:
                    found = self._find("song", title, "", sure=True)
                except Exception as error:  # the search is unofficial, so it can stop working in any way
                    print(f"   [youtube music] {type(error).__name__}: {error}")
                    found = None
                if not found:
                    raise SpotifyError(f"I couldn't find a song called {title}.")
                song = found[0]
        else:
            song = self.current_song()
            if not song or not song.get("artists") or song["uri"] == "youtube:":
                raise SpotifyError("Nothing is playing right now.")
        self.song_names.add(mine, f"{song['name']} by {song['artists'][0]['name']}")
        return song

    def name_artist(self, mine, artist):
        try:
            return super().name_artist(mine, artist)
        except Waiting:  # look the artist up on YouTube Music instead
            if not artist:
                raise
            found = self._artist_there(artist)
            if not found:
                raise SpotifyError(f"I couldn't find an artist called {artist}.")
            self.names.add(mine, found)
            return found

    def _artist_there(self, name):
        """The spelling of an artist's name on YouTube Music, or None."""
        try:
            results = self._youtube_search(name, "artists")
        except Exception as error:  # the search is unofficial, so it can stop working in any way
            print(f"   [youtube music] {type(error).__name__}: {error}")
            return None
        names = [r["artist"] for r in results if r.get("artist")]
        best = max(names, key=lambda n: alike(simplify(n), simplify(name)), default="")
        return best if alike(simplify(best), simplify(name)) >= 0.7 else None

    def is_liked(self, song):
        """Whether a song is liked in either place, also as another copy of it."""
        name, artist = song["name"], song["artists"][0]["name"]
        return any(likes.has(song) or likes.find(name, artist, by_sound=False) for likes in (self.liked, self.youtube_liked))

    # ---- finding ----

    def _youtube_search(self, query, where):
        if self._searcher is None:
            from ytmusicapi import YTMusic
            self._searcher = YTMusic()
        return self._searcher.search(query, filter=where, limit=5)

    def _find(self, kind, name, artist, sure=False):
        """The best result on YouTube Music, or None. sure means that it has to have the right name."""
        ways, query = ways_to_read(name, artist), f"{name} {artist}".strip()
        first = None
        for where in ("songs", "videos") if KIND[kind] == "songs" else (KIND[kind],):
            results = [r for r in self._youtube_search(query, where)
                       if (r.get("videoId") if KIND[kind] == "songs" else r.get("browseId"))]
            songs = [(as_song(r), r) for r in results]
            found = best_match(ways, ((*track_entry(song)[:2], (song, r)) for song, r in songs))[0]
            if found:
                return found
            close = [s for s in songs if alike(simplify(query), simplify(describe(s[0]).replace(" by ", " "))) >= 0.5
                     or set(simplify(name).split()) <= set(simplify(describe(s[0])).split())]
            first = first or (close[0] if close else None)
        return None if sure else first

    def _play_youtube(self, kind, name, artist, sure=False):
        """Play it there. Returns what is playing, or None if it isn't there either."""
        liked = self.youtube_liked.find(name, artist) if KIND.get(kind) == "songs" else None
        try:
            if kind == "liked_songs":
                found = {"name": "Your likes", "uri": "youtube:", "artists": [{"name": "YouTube Music"}], "album": {}}, {"playlistId": "LM"}
            else:
                found = (liked, {"videoId": liked["uri"].partition(":")[2]}) if liked else self._find(kind, name, artist, sure)
        except Exception as error:  # the search is unofficial, so it can stop working in any way
            print(f"   [youtube music] {type(error).__name__}: {error}")
            found = None
        if not found:
            return None
        song, result = found
        single = KIND.get(kind) == "songs"
        if single:
            address = f"watch?v={result['videoId']}&list=RDAMVM{result['videoId']}"  # goes on with songs like it
        elif kind == "artist":
            address = "watch?list=" + (result.get("shuffleId") or result.get("radioId") or "")
        else:
            address = "watch?list=" + (result.get("playlistId") or re.sub("^VL", "", result["browseId"]))
        if address.endswith("list="):
            return None
        print(f"   [youtube music] {describe(song)}")
        self.before_playing()
        self._pause_spotify()
        self.player.play(address)
        self.on_youtube, self.song_changed, self.asked_to_play = True, True, True
        self.started = {**song, "is_album": True} if kind == "album" else song if single else None
        self._showing = song if single else None
        if not self._wait_until_playing(result.get("videoId")):
            self.player.show()
            self.song_changed = False
            raise SpotifyError("YouTube Music isn't starting by itself. Have a look at its window.")
        threading.Thread(target=self.refresh_youtube_liked, daemon=True).start()
        return "Now playing your YouTube Music likes" if kind == "liked_songs" else f"Now playing {describe(song)} on YouTube Music"

    def _wait_until_playing(self, video):
        for _ in range(60):
            state = self.player.state()
            if state.get("playing") and (not video or state["id"] == video):
                if self.player.volume is not None:
                    self.player.do("volume", self.player.volume)
                return True
            time.sleep(0.25)
        return False

    # ---- what Nicole can do, wherever the music is ----

    def play(self, kind, name, artist):
        only, self.only_youtube = self.only_youtube, False
        name, artist, self.with_album = split_album(name, artist)
        if self.with_album and kind == "track":
            kind = "song"
        for text in (name, artist):
            only = only or bool(ASKED.search(text))
        name, artist = ASKED.sub("", name), ASKED.sub("", artist)
        mine = self.song_names.song(name) if kind in ("track", "song", "album") else None
        if mine:
            kind, (name, artist) = "song", mine
        elif kind in ("track", "song") and (who := jojo.asked(name)):
            theme = jojo.find(name, artist)
            if theme and not only:
                self._play_song(theme)
                return f"Now playing {jojo.theme_of(theme)} by {theme['artists'][0]['name']}"
            if theme:
                name, artist = theme["name"], theme["artists"][0]["name"]
            elif not only and not artist:
                raise SpotifyError(f"I don't know a Part {who[1]} theme for {who[0].title()}. Try it with \"on YouTube\".")
        elif kind in ("track", "song"):
            name = jojo.not_jolyne(name)
        real_artist, real_name = self.names.artist(artist) or artist, self.names.fill_in(name)
        if kind == "liked_songs" and not only:
            try:
                return super().play(kind, name, artist)
            except Waiting:
                if not self.youtube_liked.songs:
                    raise
                return self._play_youtube(kind, name, artist)
        if only:
            reply = self._play_youtube(kind, real_name, real_artist)
            if not reply:
                raise SpotifyError(f"I couldn't find {real_name} on YouTube Music.")
            return reply
        if (kind in ("track", "song") and not self.liked.find(real_name, real_artist)
                and self.youtube_liked.find(real_name, real_artist)):
            print("   (from your YouTube Music likes)")
            return self._play_youtube(kind, real_name, real_artist)
        if kind in ("track", "song") and not self._spotify_has(real_name, real_artist):
            reply = self._play_named_or_liked(kind, real_name, real_artist)
            if reply:
                return reply
        try:
            return super().play(kind, name, artist)
        except SpotifyError as error:
            if not isinstance(error, Waiting) and "found for" not in str(error):
                raise
            reply = None
            if kind == "artist":
                songs = self.liked.by_artist(real_name)
                if len(songs) >= 3:
                    return self._start({"uris": [s["uri"] for s in songs[:50]]}, f"your liked songs by {songs[0]['artists'][0]['name']}")
            elif kind in ("track", "song"):
                reply = self._play_named_or_liked(kind, real_name, real_artist)
            reply = reply or self._play_youtube(kind, real_name, real_artist)
            if not reply:
                raise
            return reply

    def _play_named_or_liked(self, kind, name, artist):
        """Play the song on YouTube Music if it's there by that very name, or else the liked song that sounds most like it."""
        reply = self._play_youtube(kind, name, artist, sure=True)
        if reply:
            return reply
        song = self.liked.guess(name, artist)
        if not song:
            return None
        print("   (sounds like one of your liked songs)")
        self._play_song(song)
        return f"Now playing {describe(song)}"

    def _spotify_has(self, name, artist):
        """Whether Spotify has a song, album or artist by this name. If it can't say, assume it does."""
        if self.names.artist(name) or self.liked.find(name, artist) or self.liked.find_album(name, artist)[0]:
            return True
        try:
            query, ways = f"{name} {artist}".strip(), ways_to_read(name, artist)
            if best_match(ways, map(track_entry, self._search("track", query)))[0]:
                return True
            return bool(self._find_albums(name, artist)[1]) or any(
                simplify(a["name"]) == simplify(name) for a in self._search("artist", query))
        except SpotifyError:
            return True

    def _start(self, body, label):
        self.before_playing()
        self._pause_youtube()
        reply = super()._start(body, label)
        self.on_youtube = False
        return reply

    def _pause_spotify(self):
        try:
            super()._call("PUT", "/me/player/pause")
        except (SpotifyError, requests.RequestException):
            pass  # it wasn't playing

    def _pause_youtube(self):
        if self.player.open:  # even if its music was started by hand
            self.player.do("pause")

    def pause_all(self):
        """Make room for something else, such as an audiobook."""
        self._pause_youtube()
        self._pause_spotify()

    def _youtube_now(self):
        """What YouTube Music is on, if it's what you're listening to, or None."""
        if not self.on_youtube:
            return None
        state = self.player.state()
        if not state:
            self.on_youtube = self.player.open  # the window may have been closed
            return None
        if not state["playing"]:
            try:
                there = super()._call("GET", "/me/player")
                if there and there.get("is_playing"):  # started in Spotify itself
                    self.on_youtube = False
                    return None
            except (SpotifyError, requests.RequestException):
                pass
        return state

    def control(self, action):
        if action != "pause":
            self.before_playing()
        if not self._youtube_now():
            if action != "pause":
                self._pause_youtube()
            return super().control(action)
        if action != "pause":
            self._pause_spotify()
        before = self.player.state().get("id")
        self.player.do(action)
        # "Previous" may just go back to the start of the same song, so don't wait long for another one.
        for _ in range({"next": 24, "previous": 6}.get(action, 0)):
            time.sleep(0.2)
            state = self.player.state()
            if state.get("title") and state.get("playing") and state["id"] != before:
                break
        self.song_changed, self.started = action != "pause", None
        return {"pause": "Paused", "resume": "Playing", "next": "Next song", "previous": "Previous song"}[action]

    def volume(self, mode, percent):
        state = self._youtube_now()
        if not state:
            return super().volume(mode, percent)
        if mode != "set":
            percent = state["volume"] + (percent if mode == "increase" else -percent)
        percent = max(0, min(100, int(percent)))
        self.player.do("volume", percent)
        return f"Volume is now {percent}%"

    def current_song(self):
        state = self._youtube_now()
        if not state:
            return super().current_song()
        if not state["title"] or state["advert"]:  # the page is still loading, or an advert
            return self._showing or self.started or {"name": "YouTube Music", "uri": "youtube:", "artists": [{"name": "YouTube"}], "album": {}}
        self._showing = {"name": state["title"], "uri": "youtube:" + state["id"], "artists": [{"name": state["artist"] or "YouTube"}],
                "album": {"name": "", "images": [{"url": state["art"]}] if state["art"] else []}}
        return self._showing

    def now_playing(self):
        state = self._youtube_now()
        if not state:
            return super().now_playing()
        return f"{'Playing' if state['playing'] else 'Paused'}: {describe(self.current_song())} on YouTube Music"

    def show_youtube(self):
        """Bring its window up, to sign in or to look around."""
        self.player.show()
        return "Here's YouTube Music"

    def like_song(self):
        if not self._youtube_now():
            return super().like_song()
        song = self.current_song()
        if song["uri"] == "youtube:":
            raise SpotifyError("The song is still loading. Try again in a moment.")
        if self.youtube_liked.has(song):
            return f"{describe(song)} is already in your YouTube Music likes"
        result = self.player.like()
        if result == "failed":
            raise SpotifyError("YouTube Music didn't accept the like.")
        self.youtube_liked.add(song)
        return f"Added {describe(song)} to your YouTube Music likes" if result == "liked" else f"I'll remember that you like {describe(song)}"

    def queue(self, name, artist):
        if ASKED.search(name) or self._youtube_now():
            raise SpotifyError("I can only queue songs on Spotify.")
        return super().queue(*(self.song_names.song(name) or (name, artist)))
