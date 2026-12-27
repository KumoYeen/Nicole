# Nicole

Say **"Nicole, play ..."** ("Hey Nicole" and "Hey Claude" work too), or hold **Ctrl+Alt+J** while you speak.

- "Play Bohemian Rhapsody by Queen"
- "Put on my gym playlist" / "Play my liked songs"
- "Queue Blinding Lights"
- After a song, Spotify goes on with songs like it. Say "Nicole, mix it up" once to give her the permission this needs. She keeps two
  private playlists for it ("Nicole's mix" and "Nicole's mix 2"), which take turns. Until then, and with Autoplay off in Spotify's settings, it isn't mixed.
- "Play DARE with the album" goes on with the album instead. "Always play DARE with its album" remembers that, and "stop playing DARE with its
  album" undoes it. The list is `Album songs.txt` in `%USERPROFILE%\.hey-claude`.
- "Play Half Blood by slayr" plays the whole album. If the album has a song with the same name, it asks which one you mean
- "Call this song X", "when I say X, I mean the song Y" or "Y is short for X" gives a song your own name (`Song names.txt`). Abbreviations
  in your likes work by themselves: "pretty young thing" plays "P.Y.T.", and "wait for you" plays "WAIT FOR U".
- "Play Jotaro's theme" works for every JoJo: Jonathan, Joseph, Jotaro, Josuke, Giorno, Jolyne and Johnny. "Jotaro's Part 4 theme" and
  "Joseph's Part 3 theme" are there too. The bar shows them by that name. The list is in `jojo.py`.
- "Call this artist Slim", "call Eminem Slim", "set a custom name for Eminem to Slim" or "when I say Slim, I mean Eminem" gives an artist your
  own name. She understands it, and says it herself. You can also edit `Artist names.txt`.
- "Like this song" adds what's playing to your Liked Songs. The first time, Spotify asks for your permission.
- "Turn it down a bit" / "Skip this" / "What song is this?"
- "How do I pronounce this song's name?" / "How do I pronounce this artist?"

## Setup

### 1. Connect Spotify (needs Premium)

1. Go to https://developer.spotify.com/dashboard and create an app. Any name works.
2. Set the Redirect URI to exactly `http://127.0.0.1:8765/callback` and tick **Web API**.
3. Copy the **Client ID**. You don't need the secret.
4. Double-click `Setup.bat`, paste the Client ID, and approve the login in your browser.

Spotify logins last 180 days. When yours runs out, run `Setup.bat` again.

### 2. The thinking part (optional)

Simple requests (play a song, album, artist or playlist, queue, pause, skip, volume) go straight to Spotify.
Anything else, like "play something relaxing" or a question, goes to a model. `USE` at the top of `brain.py` picks it:

- `"local"` (default): free, on this PC. Install [Ollama](https://ollama.com), then run `ollama pull qwen3.5:4b`.
  The very first answer can take a few minutes while the graphics card is set up. For another model, pull it and
  change `LOCAL_MODEL`.
- `"claude"`: smarter, but needs API credit. Run `ant auth login`   # or set ANTHROPIC_API_KEY, ant CLI:
  https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart

### 3. Start it

Double-click `Start Hey Claude.bat`. She has no window: look for her green icon by the clock (it may be behind the
little arrow). Click it to see what she heard, change artist names, or quit.

To test without a microphone, run `run.bat --type`.

## Good to know

- She says "Playing ... on Spotify" only for albums and songs that aren't in your Liked Songs. The bar shows every song.
- Her faces are the pictures in `faces`: happy, wink (done), wonder (thinking or asking) and worried (a problem).
- Her personality is the text called `SYSTEM` at the top of `brain.py`.
- Song requests look in your liked songs first, then search all of Spotify. The list is refreshed every 30 minutes.
- Your voice is turned into text on this PC. With `USE = "claude"`, requests that need thought are sent to Claude, as text.
- The microphone is on while the app is open, so it can hear "Nicole". Sound is only kept in memory for a few
  seconds, and is never saved or sent. For hotkey only, set `WAKE_WORD = False` at the top of `ears.py`.
- Spotify on this PC gets quieter while you speak, then goes back up.
- The Python environment, speech model and Spotify login are kept in `%USERPROFILE%\.hey-claude`.
  Delete that folder to uninstall.
- Change the hotkey letter at the top of `ears.py`, and the models at the top of `brain.py`.
- Replies are spoken by [Kokoro](https://github.com/hexgrad/kokoro), on this PC. Change `VOICE` at the top of `voice.py`.
  Its two files go in `%USERPROFILE%\.hey-claude\kokoro`: `kokoro-v1.0.onnx` and `voices-v1.0.bin`, from
  https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0. Without them, the Windows voice is used.

## Extras

- "Like this song" also works on YouTube Music. Your likes there are kept in `youtube liked.json` in her data folder, and brought up to
  date while the YouTube Music window is open. "Play my YouTube likes" plays them all.
- When the music goes on to another song, the bar shows it for a few seconds. Turn that off with `SHOW = False` at the top of `nowplaying.py`.
- Your own lines can show in the bar at a moment you pick in a song: click her icon, then **Song lines**, and write `song | time | line`.
  The words scroll by one at a time. `1:05-1:07` also says when the last word comes.
  `glitch: ...` breaks up into the next song. `wild glitch cat.png: Hey Hey` is wilder, with `pictures/cat.png` jumping on each word.
- Timers (up to 24 hours), alarms and reminders: "2 hour timer", "10 minute timer", "pasta timer for 8 minutes", "wake me up at 7", "remind me at 6 to call Mom", "how much time
  is left?", "add 5 minutes", "cancel the timer". When it rings, say "stop", or "Nicole, snooze". She has to be running and the PC awake; what
  she missed, she tells you when she's back. The bell is `sounds/timer.wav`.
- "What time is it?", "what's the date?", "how long until 6 PM?". Her clock follows the internet's time servers (`realtime.py`), and the
  PC's own clock when there is no internet.
- "Call Mom" calls through your phone, with Windows' Phone Link app. Connect your phone in Phone Link first, and make sure Phone Link opens
  `tel:` links. Click her icon, then **Contacts**, and add `Mom = her number`. She always asks first, never calls emergency numbers, and doesn't
  listen during the call. If she doesn't notice that you hung up, press Ctrl+Alt+J.
- She can read your Gmail: click her icon, then **Email**, and follow the three steps. Then ask "do I have any new emails?", "read the second
  one", "any emails from Mom?" or "has my package shipped?". She can't send or delete anything. After reading a new one
  she asks whether to mark it as read, and only does it if you say yes. What your
  emails say isn't written in her log. It does show on her bar, so also when you share your screen. The login is in `email login.bin` in her
  data folder, locked to your Windows account. With `USE = "claude"` in `brain.py`, the emails she sums up are sent to Claude.
- If she says a name wrong, write how it sounds in `Pronunciations.txt`.
- She starts when you sign in to Windows. To stop that, turn off Nicole in Task Manager under Startup apps.
- She updates herself from GitHub a minute after she starts, and every four hours. Files you changed yourself are left alone. Turn it off with
  `UPDATE = False` at the top of `online.py`.
- Her name for you is in `user name.txt` in her data folder. Lines below it can tell her more about you.
- "Nicole, equip the Thorn Ring" turns her into Noelle, and "Noelle, overclock" turns her back. They share your logins and the names you gave,
  and each has her own **Song lines**. If the other one isn't on this PC yet, she is downloaded first. After a restart, the one you installed starts.
- After changing her code, pick "Load changes" from her icon's menu or run `update.ps1`. She keeps running, and so does the music. Only
  changes to `requirements.txt` need a restart. If the new code can't be loaded, the old code stays.
- Cut her off while she talks: say "Nicole" and your new request, or just "stop". The hotkey works too. `sounds/interrupted.wav`
  plays and she shows `faces/unamused.png`. `echo.py` takes her own voice out of the microphone sound so she can hear you.
- She answers to just "Nicole" when it starts a sentence, and ignores it in the middle of one.
- `sounds/listening.wav` is the sound she makes when she starts listening. Replace it, or delete it for silence.
  `sounds/quit.wav` is the one for when she quits or an error stops her.
- "What chapter am I on in Shadow Slave?" reads `%APPDATA%\Nutty Audiobooks\places.json`, which Nutty Audiobooks
  1.6.13 and later keep. It only knows about listening done on this PC.
- "Roll a d20 with advantage", "roll 2d6 plus 3" and "flip a coin" work without the language model.
- D&D 5.5e questions are looked up in `rules/srd-5.2.1.txt`, the official free rules. It doesn't have everything in the
  paid books. This work includes material from the System Reference Document 5.2.1 ("SRD 5.2.1") by Wizards of the Coast
  LLC, available at https://www.dndbeyond.com/srd, licensed under the Creative Commons Attribution 4.0 International
  License, available at https://creativecommons.org/licenses/by/4.0/legalcode.
- She knows your D&D character, and reads it live from D&D Beyond whenever you ask about it: hit points, spell slots,
  conditions, items, prepared spells. The character has to stay public there. Weapon attacks and notes also come from the PDF, so
  after getting a new weapon, export the PDF again and say "Nicole, update my character sheet". The link is in
  `character link.txt` in the `.hey-claude` folder in your user folder. Without a connection she uses her last copy.
- Songs that aren't on Spotify play on YouTube Music, in a small window of her own. Say "... on YouTube Music" to ask for it.
  "Open YouTube Music" shows the window. Sign in there once to use YouTube Premium. The search is unofficial and may break someday.
- "Play Shadow Slave", "resume my audiobook" and "pause my book" control Nutty Audiobooks 1.6.14 and later. She continues
  where you left off, in books you have played there once.
- FL Studio questions ("how do I sidechain in FL Studio?") are looked up in `fl studio manual.txt` in the same folder,
  a personal copy of the manual on image-line.com. Please don't share that file.
