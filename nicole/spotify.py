"""Spotify login (PKCE, so no client secret) and playback control."""
import base64
import datetime
import hashlib
import http.server
import json
import os
import platform
import secrets
import time
import urllib.parse
import webbrowser
from pathlib import Path

import requests

import jojo
from liked import LikedSongs, album_entry, alike, best_match, simplify, track_entry, ways_to_read
from mix import ABOUT, NAMES, Mix
from nicknames import ArtistNames, SongNames
from pronounce import clean_title

REDIRECT_PORT = 8765
REDIRECT_URI = f"http://127.0.0.1:{REDIRECT_PORT}/callback"
SCOPES = "user-read-playback-state user-modify-playback-state playlist-read-private user-library-read user-library-modify playlist-modify-private"
TOKEN_URL = "https://accounts.spotify.com/api/token"
API = "https://api.spotify.com/v1"


class SpotifyError(Exception):
    """A problem worth telling the user about, in plain words."""



class Waiting(SpotifyError):
    """Spotify was asked too much, and won't answer this kind of request for a while."""

    def __init__(self, until):
        when = time.localtime(until)
        clock = time.strftime("%I:%M %p", when).lstrip("0")
        days = (datetime.date(*when[:3]) - datetime.date.today()).days
        super().__init__(f"Spotify won't let me look anything new up until {clock}{' tomorrow' if days == 1 else ''}. Your liked songs still work."
                         if until - time.time() > 90 else "Spotify needs a moment. Try again in a minute.")


class NeedsPermission(SpotifyError):
    """Spotify has to ask the user before this app may add this song to their Liked Songs, or without a song, before it may make her mix."""

    def __init__(self, song=None):
        super().__init__("I need your permission to change your Liked Songs." if song else "I need your permission to make a playlist.")
        self.song = song


class Spotify:
    def __init__(self, token_file):
        self.token_file = token_file
        self.liked = LikedSongs(token_file.parent / "liked.json")
        self.song_changed = False  # set when a request may have changed the song
        self.started = None  # the exact track, when a request named one
        self.names = ArtistNames(Path(os.environ.get("HEY_CLAUDE_FROM") or Path(__file__).parent) / "Artist names.txt")
        self.song_names = SongNames(Path(os.environ.get("HEY_CLAUDE_FROM") or Path(__file__).parent) / "Song names.txt")
        self.http, self.last_call = requests.Session(), 0.0
        self.searches = {}
        self.wait_file = token_file.parent / "spotify wait.json"  # when each kind of request may be made again
        self.waits = json.loads(self.wait_file.read_text()) if self.wait_file.exists() else {}
        self.mix, self.with_album, self.repeat = Mix(token_file.parent), False, None  # with_album is set when a request says so
        self.choice = None  # {"album", "song"} when it has to ask which one was meant
        self.asked_to_play = False  # set when a request started something new, not just skipped
        self.token = json.loads(token_file.read_text()) if token_file.exists() else None

    # ---- login ----

    def login(self, client_id):
        verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        state = secrets.token_urlsafe(16)
        result = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                url = urllib.parse.urlparse(self.path)
                query = dict(urllib.parse.parse_qsl(url.query))
                ok = url.path == "/callback" and secrets.compare_digest(query.get("state", ""), state)
                if ok:
                    result.update(query)
                self.send_response(200 if ok else 404)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.end_headers()
                if ok:
                    done = "code" in query
                    self.wfile.write(b"Spotify is connected. You can close this tab." if done
                                     else b"Spotify login was cancelled. You can close this tab.")

            def log_message(self, *args):
                pass

        with http.server.HTTPServer(("127.0.0.1", REDIRECT_PORT), Handler) as server:
            server.timeout = 1
            webbrowser.open("https://accounts.spotify.com/authorize?" + urllib.parse.urlencode({
                "client_id": client_id, "response_type": "code", "redirect_uri": REDIRECT_URI,
                "scope": SCOPES, "state": state,
                "code_challenge_method": "S256", "code_challenge": challenge,
            }))
            deadline = time.time() + 300
            while not result and time.time() < deadline:
                server.handle_request()
        if "code" not in result:
            raise SpotifyError(f"Spotify login didn't finish ({result.get('error', 'timed out')}).")
        before, self.token = self.token, {"client_id": client_id}
        try:
            self._token_request({"grant_type": "authorization_code", "code": result["code"],
                                 "redirect_uri": REDIRECT_URI, "code_verifier": verifier})
        except Exception:
            self.token = before  # keep the old login working
            raise

    def _token_request(self, form):
        response = requests.post(TOKEN_URL, data={**form, "client_id": self.token["client_id"]}, timeout=15)
        if response.status_code == 400:
            raise SpotifyError("The Spotify login has expired. Run Setup again.")
        response.raise_for_status()
        data = response.json()
        self.token["access_token"] = data["access_token"]
        self.token["expires_at"] = time.time() + data["expires_in"] - 60
        # Spotify sometimes replaces the refresh token; the old one then stops working.
        self.token["refresh_token"] = data.get("refresh_token") or self.token["refresh_token"]
        self.token["scope"] = data.get("scope", self.token.get("scope", ""))
        self.token_file.parent.mkdir(parents=True, exist_ok=True)
        self.token_file.write_text(json.dumps(self.token))

    # ---- requests ----

    def _call(self, method, path, params=None, body=None):
        if not self.token:
            raise SpotifyError("Spotify isn't connected yet. Run Setup first.")
        part = "/".join(path.split("/")[:3])  # Spotify limits searching, the library and the player separately
        if time.time() < self.waits.get(part, 0):
            raise Waiting(self.waits[part])
        if time.time() >= self.token["expires_at"]:
            self._token_request({"grant_type": "refresh_token", "refresh_token": self.token["refresh_token"]})
        if time.time() - self.last_call > 50:  # an idle connection may have gone dead
            self.http = requests.Session()
        self.last_call = time.time()
        response = self.http.request(method, API + path, params=params, json=body, timeout=15,
                                    headers={"Authorization": "Bearer " + self.token["access_token"]})
        if response.status_code == 429:
            seconds = response.headers.get("Retry-After", "")
            self.waits[part] = time.time() + (int(seconds) if seconds.isdigit() else 30) + 1
            self.wait_file.write_text(json.dumps(self.waits))
            print(f"   Spotify says to wait {seconds or '?'} seconds for {part}")
            raise Waiting(self.waits[part])
        if not response.ok:
            try:
                message = response.json()["error"]["message"]
            except (ValueError, KeyError, TypeError):
                message = response.reason
            raise SpotifyError(f"Spotify said: {message} ({response.status_code})")
        # Player commands answer with an empty or non-JSON body.
        if response.content and "json" in response.headers.get("Content-Type", ""):
            return response.json()
        return None

    def _device(self):
        """Return a device id to play on, opening the Spotify app if nothing is available."""
        for attempt in range(20):
            devices = [d for d in self._call("GET", "/me/player/devices")["devices"]
                       if d["id"] and not d["is_restricted"]]
            if devices:
                active = [d for d in devices if d["is_active"]]
                here = [d for d in devices if d["name"].casefold() == platform.node().casefold()]
                computers = [d for d in devices if d["type"] == "Computer"]
                return (active or here or computers or devices)[0]["id"]
            if attempt == 0:
                os.startfile("spotify:")
            time.sleep(1)
        raise SpotifyError("I opened Spotify, but it didn't become ready to play.")

    def _search(self, kind, query):
        # One request can look for the same thing more than once, so remember the latest searches.
        if (kind, query) not in self.searches:
            found = self._call("GET", "/search", {"q": query, "type": kind, "limit": 5})
            while len(self.searches) >= 20:
                self.searches.pop(next(iter(self.searches)))
            self.searches[kind, query] = [i for i in found[kind + "s"]["items"] if i]  # Spotify can return nulls
        return list(self.searches[kind, query])

    def refresh_liked(self):
        self.liked.refresh(lambda offset: self._call("GET", "/me/tracks", {"limit": 50, "offset": offset}))

    def _find_tracks(self, name, artist):
        """Tracks that fit, best first. A liked song beats Spotify's own search."""
        theme = jojo.find(name, artist)
        if theme:
            return [theme]
        liked = self.liked.find(name, artist)
        if liked:
            print("   (from your liked songs)")
            return [liked]
        return self._search("track", f"{name} {artist}".strip())

    def _find_albums(self, name, artist):
        """Albums that fit, best first. Ones with your liked songs on them win ties."""
        ways = ways_to_read(name, artist)
        liked, liked_score = self.liked.find_album(name, artist)
        try:
            results = self._search("album", " ".join(ways[-1]).strip())
        except Waiting:
            if not liked:
                raise
            results = []
        # The plain edition before special ones, and the fullest copy of it.
        results.sort(key=lambda album: (len(album["name"]), -(album.get("total_tracks") or 1)))
        found, score = best_match(ways, map(album_entry, results))
        if liked and liked_score >= score:
            return [liked], liked_score
        return ([found] if found else results), score

    def _song_or_album(self, name, artist):
        """If an album has a song with the album's own name, and that's what was asked for, return both."""
        ways = ways_to_read(name, artist)
        song = self.liked.find(name, artist)
        if not song:
            song = best_match(ways, map(track_entry, self._search("track", f"{name} {artist}".strip())))[0]
        if song:
            albums, score = self._find_albums(clean_title(song["name"]), song["artists"][0]["name"])
        else:
            albums, score = self._find_albums(name, artist)
        if not score or (albums[0].get("total_tracks") or 1) < 4:  # nothing, or a single
            return None
        album = albums[0]
        title = [(simplify(clean_title(album["name"])), "")]
        tracks = self._call("GET", f"/albums/{album['uri'].split(':')[-1]}/tracks", {"limit": 50})["items"]
        same = best_match(title, map(track_entry, tracks))[0]
        others = {simplify(t["name"]) for t in tracks if not simplify(t["name"]).startswith(title[0][0])}
        if len(others) < 3:  # a single with remixes of the one song
            return None
        return {"album": album, "song": song or {**same, "album": album}} if same else None

    def _means_album(self, name, artist):
        """Whether a request that didn't say "song" or "album" fits an album better. Songs win ties."""
        if self.liked.find(name, artist):
            return False
        ways = ways_to_read(name, artist)
        if not any(singer for _, singer in ways):  # only a title: too vague, unless you like songs from that album
            return self.liked.find_album(name)[0] is not None
        song_score = best_match(ways, map(track_entry, self._search("track", f"{name} {artist}".strip())))[1]
        albums, album_score = self._find_albums(name, artist)
        return album_score > song_score and (albums[0].get("total_tracks") or 1) > 1

    # ---- things Nicole can do ----

    def play(self, kind, name, artist):
        artist = self.names.artist(artist) or artist
        name = self.names.fill_in(name)
        if kind in ("artist", "track") and not artist and self.names.artist(name):
            kind, name = "artist", self.names.artist(name)
        if kind == "liked_songs":
            uris = [s["track"]["uri"] for s in self.liked.songs[:50]]
            if not uris:
                uris = [t["track"]["uri"] for t in self._call("GET", "/me/tracks", {"limit": 50})["items"]]
            if not uris:
                raise SpotifyError("There are no liked songs.")
            return self._start({"uris": uris}, "liked songs")

        if kind == "playlist":
            mine = [p for p in self._call("GET", "/me/playlists", {"limit": 50})["items"] if p]
            wanted = name.casefold()
            matches = ([p for p in mine if p["name"].casefold() == wanted]
                       or [p for p in mine if wanted in p["name"].casefold()])
            if matches:
                return self._start({"context_uri": matches[0]["uri"]}, f"your playlist {matches[0]['name']}")

        if kind == "track":  # it didn't say whether it's a song or an album
            try:
                self.choice = self._song_or_album(name, artist)
                if self.choice:
                    return "Do you mean the album or the song?"
                if self._means_album(name, artist):
                    kind = "album"
            except Waiting:  # then make do with the liked songs
                if not self.liked.find(name, artist) and self.liked.find_album(name, artist)[0]:
                    kind = "album"
        if kind in ("track", "song"):
            results = self._find_tracks(name, artist)
        elif kind == "album":
            results, _ = self._find_albums(name, artist)
        else:
            results = self._search(kind, f"{name} {artist}".strip())
        if not results:
            raise SpotifyError(f"No {kind} found for {name} {artist}".strip())
        best = results[0]
        if kind == "album":
            return self._play_album(best)
        if kind in ("track", "song"):
            self._play_song(best)
        else:
            self._start({"context_uri": best["uri"]}, "")
        others = "; ".join(describe(r) for r in results[1:])
        return f"Now playing {describe(best)}" + (f". Other matches: {others}" if others else "")

    def play_choice(self, which):
        """Play the "album" or the "song" after asking which one was meant."""
        if which == "album":
            return self._play_album(self.choice["album"])
        self._play_song(self.choice["song"])
        return f"Now playing {describe(self.choice['song'])}"

    def _play_song(self, song):
        # Something has to come after the song: songs like it, or the rest of its album.
        with_album, self.with_album = self.with_album, False
        if with_album or self.mix.keeps_album(song) or not self._play_mix(song):
            self._start({"context_uri": song["album"]["uri"], "offset": {"uri": song["uri"]}}, "")
        self.started = song

    def _play_mix(self, song):
        """Play the song from one of her own playlists, so that Spotify adds songs like it. Returns whether that worked."""
        if not self._may_mix():
            return False
        lists = self.mix.playlists
        turn = 1 - self.mix.last  # Spotify keeps its similar songs until another playlist needs some, so two take turns
        try:
            if lists[turn]:
                try:
                    self._fill(lists[turn], song)
                except Waiting:
                    raise
                except SpotifyError as error:
                    if "(404)" not in str(error):
                        raise
                    lists[turn] = None  # it's gone, so make another
            if not lists[turn]:
                lists[turn] = self._call("POST", "/me/playlists", None, {"name": NAMES[turn], "description": ABOUT, "public": False})["id"]
                self.mix.save(lists, 1 - turn)
                self._fill(lists[turn], song)
            self._start({"context_uri": f"spotify:playlist:{lists[turn]}", "offset": {"position": 0}}, "")
            self.mix.save(lists, turn)
        except SpotifyError as error:
            print(f"   [mix] {error}")
            return False
        if self.repeat == "context":  # or it would be this one song forever
            try:
                self._call("PUT", "/me/player/repeat", {"state": "off"})
                self.repeat = "off"
            except SpotifyError as error:
                print(f"   [mix] {error}")
        return True

    def _fill(self, playlist, song):
        self._call("PUT", f"/playlists/{playlist}/items", None, {"uris": [song["uri"]]})

    def _may_mix(self):
        return "playlist-modify-private" in self.token.get("scope", "")

    def mix_songs(self):
        """Ask for the permission that the mix needs, once."""
        if not self._may_mix():
            raise NeedsPermission()
        return "After a song, I play songs like it"

    def keep_album(self, name, keep=True):
        """Remember that a song always goes on with its album, or not anymore. Without a name it's the song that's on."""
        if name:
            found = self._find_tracks(self.names.fill_in(name), "")
            song = found[0] if found else None
        else:
            song = self.current_song()
        if not song or not song.get("artists") or song["uri"].startswith("youtube:"):
            raise SpotifyError(f"No song found for {name}" if name else "No Spotify song is playing right now.")
        self.mix.keep_album(song, keep)
        return f"{clean_title(song['name'])} will play {'with its album' if keep else 'with songs like it'}"

    def _play_album(self, album):
        # Start at the first song, even with shuffle on.
        self._start({"context_uri": album["uri"], "offset": {"position": 0}}, "")
        self.started = {**album, "album": album, "is_album": True}
        return f"Now playing the album {describe(album)}"

    def _start(self, body, label):
        self._call("PUT", "/me/player/play", {"device_id": self._device()}, body)
        self.song_changed, self.started, self.asked_to_play = True, None, True
        return f"Now playing {label}"

    def queue(self, name, artist):
        name, artist = self.names.fill_in(name), self.names.artist(artist) or artist
        results = self._find_tracks(name, artist)
        if not results:
            raise SpotifyError(f"No track found for {name} {artist}".strip())
        self._call("POST", "/me/player/queue", {"uri": results[0]["uri"], "device_id": self._device()})
        return f"Queued {describe(results[0])}"

    def known_artists(self):
        return {a["name"] for s in self.liked.songs for a in s["track"]["artists"]}

    def name_artist(self, mine, artist):
        """Remember your own name for an artist, or for the one that's playing. Returns the artist."""
        if artist:
            liked = self.known_artists()
            close = max(liked, key=lambda a: alike(simplify(a), simplify(artist)), default="")
            if alike(simplify(close), simplify(artist)) >= 0.8:
                artist = close
            else:
                found = self._search("artist", artist)
                if not found:
                    raise SpotifyError(f"I couldn't find an artist called {artist}.")
                artist = found[0]["name"]
        else:
            song = self.current_song()
            if not song or not song.get("artists"):
                raise SpotifyError("Nothing is playing right now.")
            artist = song["artists"][0]["name"]
        self.names.add(mine, artist)
        return artist

    def control(self, action):
        method, path = {"pause": ("PUT", "/me/player/pause"), "resume": ("PUT", "/me/player/play"),
                        "next": ("POST", "/me/player/next"), "previous": ("POST", "/me/player/previous")}[action]
        params = {"device_id": self._device()} if action == "resume" else None
        self._call(method, path, params)
        self.song_changed, self.started = action != "pause", None
        return {"pause": "Paused", "resume": "Playing", "next": "Next song", "previous": "Previous song"}[action]

    def volume(self, mode, percent):
        if mode != "set":
            state = self._call("GET", "/me/player")
            current = state and state["device"]["volume_percent"]
            if current is None:
                raise SpotifyError("Nothing is playing, so there's no volume to change.")
            percent = current + (percent if mode == "increase" else -percent)
        percent = max(0, min(100, percent))
        self._call("PUT", "/me/player/volume", {"volume_percent": percent})
        return f"Volume is now {percent}%"

    def current_song(self):
        state = self._call("GET", "/me/player")
        self.repeat = state and state.get("repeat_state")
        return state.get("item") if state else None

    def like_song(self):
        """Save the song that's playing to Liked Songs."""
        song = self.current_song()
        if not song:
            raise SpotifyError("Nothing is playing right now.")
        if self.liked.has(song):
            return f"{describe(song)} is already in your Liked Songs"
        if "user-library-modify" not in self.token.get("scope", ""):
            raise NeedsPermission(song)
        return self.like(song)

    def like(self, song):
        self._call("PUT", "/me/library", {"uris": song["uri"]})
        self.liked.add(song)
        return f"Added {describe(song)} to your Liked Songs"

    def now_playing(self):
        state = self._call("GET", "/me/player")
        if not state or not state.get("item"):
            return "Nothing is playing."
        return f"{'Playing' if state['is_playing'] else 'Paused'}: {describe(state['item'])}"


def card(item):
    """Title, artists and cover image address, for showing on screen."""
    images = item.get("album", item).get("images") or [{"url": None}]
    return item["name"], ", ".join(a["name"] for a in item.get("artists", [])), images[-2:][0]["url"]


def shown(item):
    """What card() gives, but a JoJo theme goes by its character: "Jotaro's theme"."""
    title, artists, art = card(item)
    return jojo.theme_of(item) or title, artists, art


def describe(item):
    artists = ", ".join(a["name"] for a in item.get("artists", []))
    return f"{item['name']} by {artists}" if artists else item["name"]
