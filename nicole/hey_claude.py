"""Say "Nicole, play ..." or hold Ctrl+Alt+J while you speak.

  python hey_claude.py          listen for "Nicole" and the hotkey
  python hey_claude.py --type   type requests instead of speaking
  python hey_claude.py --setup  connect Spotify
"""
import difflib
import importlib
import re
import os
import sys
import threading
import time
import traceback
import winsound
from pathlib import Path

import tray
import update

DATA = Path(os.environ.get("HEY_CLAUDE_HOME") or Path.home() / ".hey-claude")
HOME = Path(os.environ.get("HEY_CLAUDE_FROM") or Path(__file__).parent)  # whoever started; both use the names you gave there
OTHER, HELLO = "Noelle", "Back at full speed."  # who she can turn into, and what the bar says when she's back
SWAP = re.compile(r"(?:(?:please|now|and|you|i|it) )*(?:(?:e|re|a )?quip(?:s|ped|t)?|you picked)(?: with)? (?:(?:the|your|my|a) )?"
                  r"(?:(?:thorn|torn|throne|horn|form)\w*(?:[ -]\w+)?|\w+ ring)", re.I)  # "equip the thorn ring", and how that may be heard
SWAP_HINT = " Equip the Thorn Ring."  # so that she expects it
IN_TRAY = sys.stdout is None  # started by pythonw.exe, which has no window to print in
LOG = DATA / "log.txt"
if IN_TRAY and __name__ == "__main__":
    if not tray.only_copy():
        tray.message("Nicole is already running. Look for her icon by the clock (click the little arrow).")
        sys.exit()
    # Only holds what happened since she was last started.
    sys.stdout = sys.stderr = open(LOG, "w", encoding="utf-8", errors="replace", buffering=1)

import anthropic
import requests
import sounddevice as sd

import audiobooks
import calls
import dice
import flstudio
import inbox
import jojo
import jokes
import nicknames
import nowplaying
import online
import pronounce
import quick
import realtime
import rules
import sheet
import songlines
import timers
from brain import make_brain
from ears import HOTKEY_LETTER, WAKE_WORD, Ears, MusicDimmer
from liked import alike, simplify
from overlay import Overlay
from spotify import REDIRECT_URI, NeedsPermission, SpotifyError, card, shown
from voice import Interrupted, Voice
from youtube import Music


def setup(spotify):
    print("Connect Spotify\n")
    print("1. Open https://developer.spotify.com/dashboard and create an app.")
    print("2. Tick 'Web API', and set the Redirect URI to exactly:")
    print(f"     {REDIRECT_URI}")
    print("3. Copy the app's Client ID (not the secret).\n")
    known = DATA / "spotify client id.txt"  # from the installer for another PC
    client_id = known.read_text(encoding="utf-8-sig").strip() if known.exists() else input("Paste the Client ID here: ").strip()
    print("Approve the login in your browser...")
    spotify.login(client_id)
    print("Spotify is connected.")


def answer(brain, text):
    """Return (reply, speak). Simple requests skip the language model, and stay quiet when they work."""
    try:
        told = INBOX.answer(brain, text)
    except (requests.RequestException, anthropic.AnthropicError) as error:
        print(f"   {type(error).__name__}")
        told = "I found the email, but I can't reach the model that sums it up."
    if told:
        return told, True
    told = audiobooks.control(text)
    if told:
        reply, speak, did = told
        audiobooks.paused_here = did == "pause"
        return reply, speak
    try:
        if audiobooks.simple_control(text):
            return "Okay", False
    except OSError as error:
        print(f"   {error}")
    told = audiobooks.answer(text) or dice.answer(text) or jokes.answer(text)
    if told:
        return told, True
    try:
        if quick.asks_whats_playing(text):
            song = brain.spotify.current_song()
            if not song:
                return "Nothing is playing right now.", True
            singers = " and ".join(a["name"] for a in song["artists"][:2])
            return f"This is {pronounce.clean_title(brain.spotify.song_names.title(song))} by {brain.spotify.names.in_text(singers)}.", True
        done = quick.run(brain.spotify, text)
        if done:
            return brain.spotify.names.in_text(done), False
    except NeedsPermission:
        raise
    except SpotifyError as error:
        return str(error), True
    except requests.RequestException:
        return "I can't reach Spotify. Check the internet connection.", True
    return ask_brain(brain, text), True


RULES = rules.Rules()
SHEET = sheet.Sheet(DATA, RULES)
FL = flstudio.Manual(DATA)
INBOX = inbox.Inbox(DATA)
TIMERS = timers.Timers(DATA, realtime.now)
CONTACTS = calls.Contacts(DATA)


def ask_brain(brain, text):
    try:
        told = FL.answer(brain, text, max(RULES.last_time, SHEET.last_time))
        if told:
            RULES.last_time = SHEET.last_time = 0  # "what about ...?" is about FL Studio now
            return told
        return SHEET.answer(brain, text, RULES.last_time) or RULES.answer(brain, text) or brain.spotify.names.in_text(brain.ask(text))
    except anthropic.AuthenticationError:
        return "Claude didn't accept the sign-in. Check your API key."
    except TypeError as error:  # what the SDK raises when it finds no sign-in at all
        if "authentication" not in str(error):
            raise
        return "Claude isn't signed in yet. Follow step 2 in the README."
    except anthropic.RateLimitError:
        return "Claude is rate limited right now. Try again in a moment."
    except requests.RequestException as error:
        print(f"   {error}")
        return "I can't reach the model on this PC. Check that Ollama is running."
    except anthropic.APIConnectionError:
        return "I can't reach Claude. Check the internet connection."
    except anthropic.APIStatusError as error:
        print(f"   {error.message}")
        if "credit balance" in error.message:
            return "That one needs Claude, and your Claude account has no credit. Simple song requests still work."
        return "Claude returned an error. The details are in the window."


def pronounce_playing(brain, voice, which):
    """Work out how to say the song or artist that's playing. Returns a Reading."""
    song = brain.spotify.current_song()
    if not song:
        raise SpotifyError("Nothing is playing right now.")
    title, artists, _ = card(song)
    text = artists.split(", ")[0] if which == "artist" else pronounce.clean_title(title)
    about = f'Song: "{title}"\nArtist: {artists}\nAlbum: {song.get("album", {}).get("name", "")}'
    return pronounce.read(text, pronounce.find_language(text, about, brain.choose), voice.phonemize)


def answer_pronunciation(brain, voice, overlay, which):
    try:
        reading = pronounce_playing(brain, voice, which)
    except SpotifyError as error:
        reply = str(error)
    except (requests.RequestException, anthropic.APIError, RuntimeError, KeyError) as error:
        print(f"   {type(error).__name__}: {error}")
        reply = "Sorry, I couldn't work out how to say that one."
    else:
        print(f"Nicole: {reading.text} ({reading.language}) sounds like: {reading.sounds_like}")
        overlay.show(reading.sounds_like, f"{reading.text} · {reading.language}", seconds=12)
        if reading.language != "English":
            voice.say(f"It's {reading.language}.")
        voice.say_name(reading)
        return
    print(f"Nicole: {reply}")
    overlay.show(reply, face="worried")
    voice.say(reply, overlay.follow)


PROBLEM = re.compile(r"\b(sorry|I (can't|cannot|couldn't|didn't|don't know|am unable)|I'm (unable|not able)|didn't finish|expired|"
                     r"nothing is playing|returned an error|rate limit\w*|no credit|isn't signed in|didn't accept|"
                     r"isn't connected|no \w+ found|there are no|Spotify said)\b", re.I)


def face_for(reply):
    """Which face goes with a reply: worried about a problem, wondering about a question, otherwise happy."""
    if PROBLEM.search(reply.replace("’", "'")):
        return "worried"
    return "wonder" if reply.rstrip().endswith("?") else "happy"


def which_one(text):
    """Understand the answer to "the album or the song?". Returns "album", "song", "neither" or None if unclear."""
    words = re.findall(r"[a-z]+", text.lower())
    if re.search(r"\b(never ?mind|neither|cancel|stop|nothing|forget it)\b", text, re.I):
        return "neither"
    album = any(difflib.get_close_matches(w, ["album", "albums"], 1, 0.7) for w in words)
    album = album or bool({"whole", "full", "entire", "all"} & set(words))
    song = any(difflib.get_close_matches(w, ["song", "songs", "track", "single"], 1, 0.75) for w in words)
    return None if album == song else "album" if album else "song"


def ask_which(spotify, ears, voice, overlay, dimmer):
    """Ask whether the album or the song was meant, then play it. Returns the reply, or None if nothing plays."""
    choice = spotify.choice
    title, artists, _ = card(choice["song"])
    dimmer.dim()
    try:
        for question in ("The album, or the song?", "Sorry, was that the album, or the song?"):
            print(f"Nicole: {question}")
            overlay.show("Album or song?", f"{pronounce.clean_title(title)} · {artists}", seconds=15, face="wonder")
            voice.say(question)
            text = ears.next_answer()
            print(f"You: {text or '(nothing)'}")
            which = which_one(text)
            if which or not text:
                break
        if which in ("album", "song"):
            return spotify.play_choice(which)
        overlay.show("Okay, never mind", seconds=2)
    except (SpotifyError, requests.RequestException) as error:
        print(f"   {error}")
        reply = str(error) if isinstance(error, SpotifyError) else "I can't reach Spotify."
        overlay.show(reply, face="worried")
        voice.say(reply, overlay.follow)
    finally:
        spotify.choice = None
        dimmer.restore()
    return None


def ask_yes(ears, voice, overlay, dimmer, question, title, below=""):
    """Ask something that only a clear yes agrees to. Returns (whether you said yes, what you said)."""
    dimmer.dim()
    try:
        print(f"Nicole: {question}")
        overlay.show(title, below, seconds=15, face="wonder")
        voice.say(question)
        text = ears.next_answer("Yes, please. No, thanks.")
        print(f"You: {text or '(nothing)'}")
        return calls.says_yes(text), text
    finally:
        dimmer.restore()


def call(who, spotify, ears, voice, overlay, dimmer):
    """Call someone after you said yes, and keep quiet until the call is over."""
    name, number = who
    if not ask_yes(ears, voice, overlay, dimmer, f"Call {name}?", f"Call {name}?", "Yes or no")[0]:
        overlay.show("Okay, I won't call", seconds=2)
        return
    overlay.show(name, "Calling...", seconds=6)
    try:
        audiobooks.make_way()
        spotify.pause_all()
    except (SpotifyError, requests.RequestException, OSError) as error:
        print(f"   Couldn't pause: {error}")
    ears.close_microphone()  # it is for the call now
    signs = calls.Signs()
    try:
        calls.start(number)
        print("(Calling. Not listening until it's over.)")
        how = calls.wait_until_over(signs, ears.hotkey_pressed, lambda: overlay.show(f"Ctrl+Alt+{HOTKEY_LETTER} when you're done", "I'm not listening now", seconds=8))
        print(f"(The call is over: {how}.)")
        overlay.show("Welcome back", "I'm listening again", seconds=3)
    except OSError as error:
        print(f"   {error}")
        overlay.show("Phone Link didn't open", seconds=5, face="worried")
    finally:
        signs.close()
        ears.forget()


def like_with_permission(spotify, voice, overlay, song):
    """Open Spotify's permission page, then like the song. Without a song, it's for her mix. Only needed the first time."""
    question = f"I need your permission to {'like songs' if song else 'make my mix'}. Press Agree in your browser."
    print(f"Nicole: {question}")
    overlay.show("Press Agree in your browser", "So I can add to your Liked Songs" if song else "So I can go on with similar songs", seconds=20, face="wonder")
    voice.say(question)
    try:
        spotify.login(spotify.token["client_id"])
        return (spotify.like(song) if song else spotify.mix_songs()), False
    except SpotifyError as error:
        return str(error), True
    except (requests.RequestException, OSError) as error:
        print(f"   {error}")
        return "Sorry, that didn't work." + (" The song wasn't added." if song else ""), True


def is_liked(spotify, song):
    """Whether a song is in Liked Songs, also as another copy of it, such as the single. Albums never are."""
    if song.get("is_album"):
        return False
    return spotify.is_liked(song)


def show_song(brain, voice, overlay, reply, last_uri):
    """Show the song that just started. Say its name too if it was asked for and isn't a liked song."""
    spotify = brain.spotify
    song = spotify.started
    try:
        for _ in range(0 if song else 4):  # Spotify takes a moment to report a new song
            time.sleep(0.7)
            song = spotify.current_song()
            if song and song["uri"] != last_uri:
                break
    except (SpotifyError, requests.RequestException) as error:
        print(f"   Couldn't get the song name: {error}")
    if not song:
        overlay.show(reply)
        return
    spotify.last_shown = song
    overlay.show(*shown(song), seconds=8)
    if spotify.asked_to_play and not is_liked(spotify, song):
        title, artist = (sayable(name, song, brain, voice) for name in
                         (pronounce.clean_title(spotify.song_names.title(song)), spotify.names.spoken(song["artists"][0]["name"])))
        voice.say_playing(f"ðɪ ˈælbəm {title}" if song.get("is_album") else title, artist,
                          *(["jˈutˌub mjˈuzɪk"] if song["uri"].startswith("youtube:") else []))


def sayable(name, song, brain, voice):
    """The sounds of a name. Names in other alphabets need their own language, or they'd be spelled out."""
    try:
        if not pronounce.latin(name):
            title, artists, _ = card(song)
            language = pronounce.find_language(name, f'Song: "{title}"\nArtist: {artists}', brain.choose)
            return pronounce.read(name, language, voice.phonemize).phonemes
    except (requests.RequestException, anthropic.APIError, RuntimeError, KeyError) as error:
        print(f"   {type(error).__name__}: {error}")
    return pronounce.tidy(voice.sounds_of(name))


def refresh_liked(spotify):
    """Keep the list of liked songs up to date while the app runs."""
    while not spotify.replaced:
        try:
            spotify.refresh_liked()
            print(f"(Loaded {len(spotify.liked.songs)} liked songs.)")
        except (SpotifyError, requests.RequestException, OSError) as error:
            print(f"   Couldn't load your liked songs: {error}")
        time.sleep(1800)


def goodbye(wait=True, sound="quit.wav"):
    """Play the sound she makes when she quits or has to stop, or turns into the other one. Delete it from sounds for silence."""
    file = Path(__file__).parent / "sounds" / sound
    if file.exists():
        try:
            winsound.PlaySound(str(file), winsound.SND_FILENAME | (0 if wait else winsound.SND_ASYNC))
        except RuntimeError as error:
            print(f"   Couldn't play {sound}: {error}")


def stopped(reason):
    """Tell you why she had to stop."""
    if IN_TRAY:
        goodbye(wait=False)  # plays while the message is up
        tray.message(reason)
    else:
        goodbye()


def menu():
    """What's in the menu of her icon, and what happens when Quit is picked."""
    def leave():
        import comtypes
        comtypes.CoInitialize()
        MusicDimmer(DATA)  # turns the music back up if she was in the middle of listening
        goodbye()
        os._exit(0)

    names, songs = HOME / "Artist names.txt", HOME / "Song names.txt"
    return [("What she heard", lambda: os.startfile(LOG)),
            ("Artist names", lambda: os.startfile(names)),
            ("Song names", lambda: os.startfile(songs)),
            ("Song lines", lambda: os.startfile(songlines.FILE)),
            ("Email", INBOX.open_window),
            ("Contacts", lambda: os.startfile(CONTACTS.file)),
            ("Load changes", lambda: menu.icon.update.set())], leave


def show_in_tray():
    """Put her icon by the clock."""
    menu.icon = tray.Tray(*menu())
    return menu.icon


def get_ready_to_swap(overlay):
    """Find the other one, or get her from GitHub. The next update.load() then turns this one into her."""
    folder = HOME if HOME != Path(__file__).parent else HOME.parent / OTHER
    if not (folder / "hey_claude.py").exists():
        overlay.show(f"Getting {OTHER}...", seconds=120, face="wonder")
        online.get_other(folder, OTHER.lower())
    os.environ["HEY_CLAUDE_HOME"], os.environ["HEY_CLAUDE_FROM"] = str(DATA), str(HOME)  # she uses the same logins and names
    update.going = folder


def continue_from(old):
    """Make a new brain that goes on where the old one was, after an update."""
    spotify = Music(DATA / "spotify.json")
    spotify.take_over(old.spotify)
    brain = make_brain(spotify)
    if not getattr(update, "swapped", False):  # Nicole and Noelle each have their own conversation
        brain.history, brain.last_used = old.history, old.last_used
    return brain


def arrive(overlay, before):
    """Nicole takes over from Noelle: her bar glitches, and falls apart into Nicole's."""
    overlay.calm, began = True, time.perf_counter()
    overlay.show("Overclock", seconds=10, face="guest", glitch=float("inf"))  # looks just like Noelle's bar, and covers it
    while not getattr(overlay, "shown", False) and time.perf_counter() - began < 5:
        time.sleep(0.005)
    glitch, ends = overlay.glitch, time.perf_counter() + 1.3
    if glitch:
        glitch.times, glitch.ends = [ends - 1.3], ends
    before.close()
    goodbye(wait=False, sound="overclock.wav")
    time.sleep(max(0, ends - time.perf_counter()))
    if glitch and overlay.glitch is glitch:  # not if you already said something to her
        overlay.calm = False
        overlay.show("Nicole", HELLO, seconds=3, casual=True)


def listen(brain, icon=None, engines=None):
    """Listen and answer. Only returns to make room for changed code, with the engines that are worth keeping."""
    swapped = getattr(update, "swapped", False)
    if icon and engines:  # after an update or a swap, these are still the old ones
        importlib.reload(update)
        importlib.reload(tray)
        menu.icon = icon
        tray.Tray.become(icon, *menu())
    if not engines:
        print("Loading speech recognition...")
        engines = {}
    ears, voice = Ears(DATA, engines.get("ears")), Voice(DATA, engines.get("voice"))
    before = engines.pop("overlay", None)  # the other one's bar, if it is still there
    overlay, dimmer = Overlay(before and before.faces.get("happy")), MusicDimmer(DATA)
    ears.echo.cross, ears.echo.power = engines.get("echo", (None, None))
    def leave():
        if icon and icon.update.is_set():
            raise update.Wanted
        TIMERS.check()
    ears.leave, ears.always = leave, lambda: TIMERS.check(overlay, late=3)  # a TV that talks on and on doesn't hold it back
    ears.also_listen_for = lambda: (SWAP_HINT if icon else "") + audiobooks.listen_for() + FL.listen_for() + SHEET.listen_for() + CONTACTS.listen_for() + jojo.HINT
    ears.on_sound = overlay.hear
    spotify = brain.spotify
    spotify.before_playing, audiobooks.before_playing = audiobooks.make_way, spotify.pause_all  # one thing at a time
    threading.Thread(target=refresh_liked, args=(spotify,), daemon=True).start()
    nowplaying.NowPlaying(spotify, overlay)
    songlines.SongLines(spotify, overlay)
    if icon:
        online.Updates(spotify, icon)
    if not ears.register_hotkey():
        if not WAKE_WORD:
            sys.exit(f"Another program already uses Ctrl+Alt+{HOTKEY_LETTER}. Change HOTKEY_LETTER in ears.py.")
        print(f"(Another program uses Ctrl+Alt+{HOTKEY_LETTER}, so only the wake word will work.)")

    def woken():
        overlay.bubble()
        voice.chime()
        dimmer.dim()

    def cut_off():
        overlay.bubble("unamused")
        voice.chime(interrupted=True)
        dimmer.dim()

    def talk(saying, say, rings=False):
        """Say something that you can interrupt, or ring. Returns a function that gets your new request if you did, or None."""
        voice.ready()
        voice.listen_for_key = ears.hotkey_pressed
        watch = ears.watch(saying, lambda: voice.played, voice.hush)
        dimmer.dim()
        try:
            say()
        except Interrupted:
            pass
        finally:
            voice.listen_for_key = lambda: False
            if watch:
                watch.stop()
            interrupted = voice.hushed
            if interrupted:
                time.sleep(0.1)  # she fades out
            voice.ready()
            dimmer.restore()
        if not interrupted:
            return None
        print("(You interrupted her.)")
        if not (watch and watch.heard):
            return lambda: ears.held_request(cut_off)
        if watch.only_quiet and not rings:  # she doesn't mind when you stop a timer
            cut_off()
        return lambda: ears.rest_of(watch, cut_off, voice.mhm)

    if WAKE_WORD:
        print('Ready. Say "Nicole, play ..." The microphone is on while she is running.')
    print(f"{'Or hold' if WAKE_WORD else 'Ready. Hold'} Ctrl+Alt+{HOTKEY_LETTER} while you speak.")
    if icon:
        icon.say('Listening for "Nicole"' if WAKE_WORD else f"Hold Ctrl+Alt+{HOTKEY_LETTER} to talk")
    if before and swapped is True:
        threading.Thread(target=arrive, args=(overlay, before), daemon=True).start()
    elif before:
        before.close()
    if swapped == "failed":
        overlay.show(f"I couldn't turn into {OTHER}", seconds=4, face="worried")
    elif swapped and not before:
        overlay.show("Nicole", HELLO, seconds=3)

    def make_room(bar_stays=False):
        icon.update.clear()
        ears.close()
        if not bar_stays:
            overlay.close()
        return {"overlay": overlay if bar_stays else None, "ears": (ears.model, ears.wake_model), "voice": voice.kokoro, "echo": (ears.echo.cross, ears.echo.power)}

    interruption, keep = None, False
    while True:
        try:
            text = interruption() if interruption else ears.next_request(woken, voice.mhm, keep)
            keep = False
        except update.Wanted:
            return make_room()
        except timers.Due:
            text = timers.Due
        except sd.PortAudioError as error:
            print(f"Microphone problem, trying again: {error}")
            ears.close_microphone()
            overlay.hide()
            time.sleep(3)
            try:
                ears.look_for_microphones()
            except sd.PortAudioError as problem:
                print(f"   Couldn't look for microphones: {problem}")
            continue
        finally:
            dimmer.restore()
        was_cut_off, interruption = bool(interruption), None
        if text is timers.Due:
            title, below, say, goes_on = TIMERS.take()
            print(f"({below}: {title})")
            overlay.show(title, below, seconds=timers.RING_FOR + 30 if goes_on else 12)
            interruption = talk(say, lambda: timers.ring(voice, say, goes_on), rings=True)
            if goes_on and not interruption:
                overlay.hide()
            continue
        if not text:
            if text is None:
                if was_cut_off:
                    ears.forget()
                    time.sleep(1)  # long enough to see her face; what you say meanwhile is kept
                    keep = True
                overlay.hide()  # false alarm, or you only wanted her to be quiet
            else:
                overlay.show("I didn't catch that", seconds=2, face="worried")
            continue
        print(f"You: {text}")
        said = [part for part in re.split(r"[\s]*[.,!?]+[\s]*", text) if part and part.lower() != "please"]  # you may have to say it twice
        if icon and said and all(SWAP.fullmatch(part) for part in said):
            try:
                get_ready_to_swap(overlay)
            except (requests.RequestException, OSError, ValueError, KeyError) as error:
                print(f"   Couldn't get {OTHER}: {type(error).__name__}: {error}")
                overlay.show(f"I couldn't get {OTHER}", seconds=4, face="worried")
                continue
            print(f"(Turning into {OTHER})")
            overlay.calm = True
            overlay.show("Thorn Ring", seconds=30, face="unamused")
            time.sleep(0.5)  # until the bar has changed
            overlay.crack()  # it is whole at the loudest moment of the sound
            goodbye(wait=False, sound="swap.wav")  # goes on until the other one is here
            time.sleep(1.1)  # then the ominous part begins
            overlay.hide()
            time.sleep(0.7)  # until she's gone
            return make_room()
        told = TIMERS.answer(text)
        if told:
            title, below, speak = told
            print(f"Nicole: {title}{below and ' · '}{below}")
            overlay.show(title, below, seconds=max(4, len(title) / 12), face=("wonder" if "?" in title else "happy") if speak else "wink")
            if speak:
                interruption = talk(title, lambda: voice.say(title, overlay.follow))
            continue
        who = CONTACTS.wants(text)
        if isinstance(who, tuple):
            call(who, spotify, ears, voice, overlay, dimmer)
            continue
        overlay.think()
        song_name, naming = nicknames.wants_song_name(text, spotify.knows_song), None
        if not song_name:
            naming, artists = nicknames.wants_name(text, spotify.known_artists()), spotify.known_artists()
            if naming and naming[1] and spotify.knows_song(naming[1]) and not any(
                    alike(simplify(naming[1]), simplify(a)) >= 0.86 for a in artists):
                song_name = naming  # "set a custom name for TTYL to ..."
        if song_name or naming or nicknames.about_naming(text):
            try:
                if not (song_name or naming):
                    reply = nicknames.HELP_NAMING
                elif song_name:
                    reply = f"Okay, I'll call {pronounce.clean_title(spotify.name_song(*song_name)['name'])} {song_name[0]}."
                else:
                    reply = f"Okay, I'll call {spotify.name_artist(*naming)} {naming[0]}."
            except SpotifyError as error:
                reply = str(error)
            except (requests.RequestException, OSError) as error:
                print(f"   {error}")
                reply = "Sorry, I couldn't save that name."
            print(f"Nicole: {reply}")
            overlay.show(reply, face="wink" if reply.startswith("Okay") else "worried")
            interruption = talk(reply, lambda: voice.say(reply, overlay.follow))
            continue
        who = who or CONTACTS.wants(text, sure=False)
        if who:
            print(f"Nicole: {who}")
            overlay.show(who, seconds=max(6, len(who) / 12), face="worried")
            interruption = talk(who, lambda: voice.say(who, overlay.follow))
            continue
        which = pronounce.wants(text)
        if which:
            interruption = talk("", lambda: answer_pronunciation(brain, voice, overlay, which))
            continue
        try:
            before = spotify.current_song()
        except (SpotifyError, requests.RequestException):
            before = None
        spotify.song_changed = spotify.asked_to_play = False
        spotify.choice = None
        try:
            reply, speak = answer(brain, text)
        except NeedsPermission as needed:
            reply, speak = like_with_permission(spotify, voice, overlay, needed.song)
        if spotify.choice and not spotify.song_changed:
            reply = ask_which(spotify, ears, voice, overlay, dimmer)
            if not reply:
                continue
        print("Nicole: (something from your email)" if INBOX.private else f"Nicole: {reply}")
        reply = reply.split(". Other matches")[0]
        if spotify.song_changed:
            interruption = talk(reply, lambda: show_song(brain, voice, overlay, reply, before and before["uri"]))
            continue
        # Requests that just work get no spoken answer, only a wink.
        overlay.show(reply, seconds=max(6, len(reply) / 12), face=face_for(reply) if speak else "wink")
        if speak:
            interruption = talk(reply, lambda: voice.say(reply, overlay.follow))
        if INBOX.unread and not interruption:
            uid = INBOX.unread
            yes, said = ask_yes(ears, voice, overlay, dimmer, "Should I mark it as read?", "Mark it as read?", "Yes or no")
            if yes:
                done = INBOX.mark(uid)
                overlay.show(done, seconds=3, face="wink" if done == "Marked as read" else "worried")
            elif said and not calls.says_no(said) and INBOX._understand(said.strip(" .,!?")):
                interruption = lambda: said  # such as "read the next one"
            else:
                overlay.show("Okay, I'll leave it unread", seconds=2)


def main():
    spotify = Music(DATA / "spotify.json")
    if "--setup" in sys.argv:
        return setup(spotify)
    if not spotify.token:
        sys.exit("Spotify isn't connected yet. Run Setup.bat first.")
    icon = show_in_tray() if IN_TRAY else None
    try:
        brain = make_brain(spotify)
        if "--type" in sys.argv:
            while True:
                print("Nicole:", answer(brain, input("You: "))[0])
        code, engines = sys.modules[__name__], None
        while True:
            engines = code.listen(brain, icon, engines)
            new = update.load()
            if new:
                try:
                    old, brain = brain, new.continue_from(brain)
                    old.spotify.replaced, code = True, new
                except Exception as error:  # then go on with the old code
                    print(f"   Couldn't switch to the changes: {type(error).__name__}: {error}")
    except (KeyboardInterrupt, EOFError):
        print("\nBye.")
        goodbye()


if __name__ == "__main__":
    try:
        main()
    except SpotifyError as error:
        stopped(str(error))
        sys.exit(str(error))
    except SystemExit as stop:
        if isinstance(stop.code, str):
            stopped(stop.code)
        raise
    except Exception:
        traceback.print_exc()
        stopped(f"Something went wrong, so Nicole had to stop. The details are in {LOG}")
        sys.exit(1)
