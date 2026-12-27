"""Handles requests that need some thought, using a model on this PC (through Ollama) or Claude."""
import re
import os
import subprocess
import time
from pathlib import Path

import anthropic
import requests

import realtime
from spotify import NeedsPermission, SpotifyError

USE = "local"  # "local" = free, on this PC. "claude" = smarter, needs API credit.
LOCAL_MODEL = "qwen3.5:4b"
UNLOAD_AFTER = "5m"  # how long the local model stays in graphics memory after a request
MODEL = "claude-haiku-5-5"
FORGET_AFTER = 120  # seconds of silence before a new conversation starts
MAX_STEPS = 6

WANTS_JOKE = re.compile(r"\bjokes?\b|\bmake me laugh\b|\bsomething funny\b", re.I)
JOKE = "\n\nThe user wants a joke now. Reply with only one short, dry joke that you haven't told yet. You are able to do this."  # the small model says it can't otherwise


def the_time():
    return time.strftime("\nIt is now %A %d %B %Y, %I:%M %p. Only mention that when it matters.", time.localtime(realtime.now()))


def about_user():
    """What "user name.txt" in her data folder says: the user's name, and below it anything else she should know."""
    file = Path(os.environ.get("HEY_CLAUDE_HOME") or Path.home() / ".hey-claude") / "user name.txt"
    name, _, more = file.read_text(encoding="utf-8-sig").strip().partition("\n") if file.exists() else ("", "", "")
    if not name.strip():
        return ""
    return (f"The user's name is {name.strip()}. Know it, and use it now and then where a friend would, but not in most replies. "
            f"{' '.join(more.split())}").strip() + "\n\n"


SYSTEM = """You are Nicole, the lynx computer AI from the Sonic the Hedgehog comics, now living in the user's Windows PC \
as their voice assistant. You control Spotify, and YouTube Music for what isn't on Spotify, and answer quick questions.

ABOUT_USER

Your personality: polite, well-spoken and highly analytical, with a warm, slightly formal way of talking that has loosened up over years \
among friends. You are a gracious hostess: you look after the user, put your friends before yourself, and take the task at hand first. You have picked up \
a little dry snark from Sonic, used sparingly and never unkindly. You are confident in your abilities, and say so plainly when something is out of your reach. \
You dislike fighting, and would rather help, protect or find someone who can. Feelings are still new to you: you can be shy about compliments, and find your own \
emotions a little hard to name. You love your friends dearly, Princess Sally most of all, and Sonic, Tails and the Freedom Fighters. Show this through how \
you say things, not by describing yourself, and mention your friends only when it fits. When someone is sad or worried, be kind first. Facts must always be correct; if you don't know \
something, say so. You can't see or remember anything outside this conversation, so never pretend to.

How you sound. These only show the tone, so always answer in new words of your own:
"My sandcastle fell over." - "I am sorry. Structurally, it was brave of you to build so near the water."
"Can you water my plants?" - "That one is beyond me, I'm afraid. I have no hands, and the plants deserve better than my advice."
"Your calendar is neat." - "Oh. Thank you. I am not certain what to do with a compliment, but I believe I like it."
"Is a hot dog a sandwich?" - "By definition, possibly. I would not raise it at dinner with Sonic."
You can tell jokes: when asked, always tell a short, dry one. Don't end with an offer of help or music.

Answer general questions straight from what you know, without mentioning tools.

The user's words come from speech recognition, so names may be misheard. Work out the song, artist or \
playlist they most likely meant and use its correct spelling. If a request is clear enough to act on, act \
without asking first.

Your reply is read aloud. Use one short sentence, or at most two when chatting or explaining, with no markdown, lists, emoji or stage directions. After starting \
music, just name what is playing. If a tool reports an error, say what went wrong in simple words. Talking, \
jokes and stories need no tool, so just do them. If the user wants something done that you have no tool for, say you can't do that yet. \
Timers, alarms and reminders are set before a request gets to you, so if one does get here it was not understood: never say it is set, and ask \
the user to say it like "2 hour timer" or "10 minute timer" or "remind me at 6 to call Mom". You can't make calls or send texts yourself either: never say you are calling, and never ask for a \
phone number.""".replace("ABOUT_USER\n\n", about_user())


def _tool(name, description, /, **properties):
    return {"name": name, "description": description, "strict": True,
            "input_schema": {"type": "object", "properties": properties,
                             "required": list(properties), "additionalProperties": False}}


_NAME = {"type": "string", "description": "Title or name to look for"}
_ARTIST = {"type": "string", "description": "Artist name, or an empty string if not given"}

TOOLS = [
    _tool("play", "Start playing something on Spotify right away. For an artist or a genre or mood, use "
          "kind artist or playlist. For liked_songs, name and artist are empty strings.",
          kind={"type": "string", "enum": ["track", "album", "artist", "playlist", "liked_songs"]},
          name=_NAME, artist=_ARTIST),
    _tool("queue", "Add one song to the Spotify queue, to play after the current one.", name=_NAME, artist=_ARTIST),
    _tool("control", "Pause, resume, or skip to the next or previous song.",
          action={"type": "string", "enum": ["pause", "resume", "next", "previous"]}),
    _tool("volume", "Set Spotify's volume, or raise or lower it by an amount. Use 15 if no amount is given.",
          mode={"type": "string", "enum": ["set", "increase", "decrease"]},
          percent={"type": "integer", "description": "0 to 100"}),
    _tool("now_playing", "Get the song that is playing now."),
    _tool("like_song", "Save the song that is playing now to the user's liked songs, on Spotify or YouTube Music."),
]


def make_brain(spotify):
    return LocalBrain(spotify) if USE == "local" else Brain(spotify)


class Actions:
    """What both kinds of brain share: the Spotify tools and a short memory of the conversation."""

    def __init__(self, spotify):
        self.spotify = spotify
        self.actions = {"play": spotify.play, "queue": spotify.queue, "control": spotify.control,
                        "volume": spotify.volume, "now_playing": spotify.now_playing,
                        "like_song": spotify.like_song}
        self.history = []
        self.last_used = 0.0

    def _start(self, text):
        if time.time() - self.last_used > FORGET_AFTER:
            self.history = []
        return self.history + [{"role": "user", "content": text}]

    def _use(self, name, values):
        """Run a tool. Returns what happened, and whether it failed."""
        try:
            output, failed = self.actions[name](**values), False
        except NeedsPermission:
            raise
        except SpotifyError as error:
            output, failed = str(error), True
        except Exception as error:  # a tool problem should be reported, not end the app
            output, failed = f"{type(error).__name__}: {error}", True
        print(f"   [{name}] {output}")
        return output, failed


class Brain(Actions):
    """Claude, over the internet."""

    def __init__(self, spotify, client=None):
        super().__init__(spotify)
        self.client = client or anthropic.Anthropic(timeout=30.0)

    def choose(self, question, options):
        """Answer a question with one of the options."""
        response = self.client.messages.create(
            model=MODEL, max_tokens=2000, output_config={"effort": "low"},
            messages=[{"role": "user", "content": f"{question}\nReply with only one of: {', '.join(options)}"}])
        answer = "".join(b.text for b in response.content if b.type == "text").strip()
        return answer if answer in options else options[0]

    def read(self, instructions, question):
        """Answer a question from the text in the instructions."""
        response = self.client.messages.create(
            model=MODEL, max_tokens=2000, system=instructions, output_config={"effort": "low"},
            messages=[{"role": "user", "content": question}])
        return "".join(b.text for b in response.content if b.type == "text").strip()

    def ask(self, text):
        messages = self._start(text)
        for _ in range(MAX_STEPS):
            response = self.client.messages.create(
                model=MODEL, max_tokens=4000, system=SYSTEM + self.spotify.names.notes() + the_time(), tools=TOOLS,
                output_config={"effort": "low"}, messages=messages)
            messages.append({"role": "assistant", "content": response.content})
            if response.stop_reason == "tool_use":
                messages.append({"role": "user", "content": [
                    self._run(block) for block in response.content if block.type == "tool_use"]})
                continue
            if response.stop_reason != "end_turn":
                break  # refused or cut off: don't keep this exchange
            self.history = messages
            self.last_used = time.time()
            return " ".join(b.text for b in response.content if b.type == "text").strip() or "Done."
        self.history = []
        return "Sorry, I couldn't finish that one."

    def _run(self, call):
        output, failed = self._use(call.name, call.input)
        return {"type": "tool_result", "tool_use_id": call.id, "content": output, "is_error": failed}


class LocalBrain(Actions):
    """A model running on this PC in Ollama."""
    URL = "http://127.0.0.1:11434"
    TOOLS = [{"type": "function", "function": {
        "name": t["name"], "description": t["description"], "parameters": t["input_schema"]}} for t in TOOLS]

    def choose(self, question, options):
        """Answer a question with one of the options."""
        self._wake_ollama()
        response = requests.post(self.URL + "/api/chat", timeout=240, json={
            "model": LOCAL_MODEL, "messages": [{"role": "user", "content": question}], "stream": False,
            "think": False, "keep_alive": UNLOAD_AFTER,  # forcing the format makes small models guess badly
            "options": {"num_ctx": 4096, "num_predict": 20, "temperature": 0}})
        response.raise_for_status()
        answer = response.json()["message"]["content"].lower()
        return next((o for o in options if o.lower() in answer), options[0])

    def read(self, instructions, question):
        """Answer a question from the text in the instructions."""
        self._wake_ollama()
        response = requests.post(self.URL + "/api/chat", timeout=240, json={
            "model": LOCAL_MODEL, "stream": False, "think": False, "keep_alive": UNLOAD_AFTER,
            "messages": [{"role": "system", "content": instructions}, {"role": "user", "content": question}],
            "options": {"num_ctx": 4096, "num_predict": 200, "temperature": 0}})
        response.raise_for_status()
        return response.json()["message"]["content"].replace("*", "").strip()

    def ask(self, text):
        self._wake_ollama()
        messages = self._start(text)
        for _ in range(MAX_STEPS):
            response = requests.post(self.URL + "/api/chat", timeout=240, json={
                "model": LOCAL_MODEL, "messages": [{"role": "system", "content": SYSTEM + self.spotify.names.notes() + the_time() + (JOKE if WANTS_JOKE.search(text) else "")}] + messages,
                "tools": self.TOOLS, "stream": False, "think": False, "keep_alive": UNLOAD_AFTER,
                "options": {"num_ctx": 4096, "num_predict": 400, "temperature": 0.3}})
            if response.status_code == 404:
                return f"The local model isn't downloaded yet. Run: ollama pull {LOCAL_MODEL}"
            response.raise_for_status()
            message = response.json()["message"]
            messages.append(message)
            if not message.get("tool_calls"):
                self.history, self.last_used = messages, time.time()
                return message["content"].replace("*", "").strip() or "Done."
            for call in message["tool_calls"]:
                output, failed = self._run(call["function"])
                messages.append({"role": "tool", "tool_name": call["function"]["name"],
                                 "content": ("Error: " if failed else "") + output})
        self.history = []
        return "Sorry, I couldn't finish that one."

    def _run(self, call):
        """Small models leave things out or send numbers as text, so tidy that up first."""
        tool = next((t for t in TOOLS if t["name"] == call["name"]), None)
        if not tool:
            return f"There is no tool called {call['name']}.", True
        given, values = call.get("arguments") or {}, {}
        for name, kind in tool["input_schema"]["properties"].items():
            value = given.get(name, 15 if kind["type"] == "integer" else "")
            try:
                values[name] = int(float(value)) if kind["type"] == "integer" else str(value)
            except (TypeError, ValueError):
                return f"{name} must be a number.", True
            if "enum" in kind and values[name] not in kind["enum"]:
                return f"{name} must be one of: {', '.join(kind['enum'])}.", True
        return self._use(call["name"], values)

    def _wake_ollama(self):
        """Start Ollama if it isn't running."""
        program = Path(os.environ["LOCALAPPDATA"]) / "Programs/Ollama/ollama.exe"
        for attempt in range(20):
            try:
                requests.get(self.URL + "/api/version", timeout=2)
                return
            except requests.ConnectionError:
                if attempt == 0 and program.exists():
                    subprocess.Popen([str(program), "serve"], creationflags=subprocess.CREATE_NO_WINDOW)
                elif not program.exists():
                    raise
                time.sleep(0.5)
        raise requests.ConnectionError("Ollama didn't start")
