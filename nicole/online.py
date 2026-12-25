"""Keeps Nicole up to date. files.json says where her newest files are, and which ones she got last time.

Files you changed yourself are left alone, and so are your names, logins and likes. New code is tried out first."""
import hashlib
import json
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath

import requests

UPDATE = True  # False = never look for updates
FIRST, EVERY = 60, 4 * 3600  # seconds after she starts, and between looks
FOLDER = Path(__file__).parent
NEEDS_RESTART = {"requirements.txt"}


def print_of(data):
    return hashlib.sha256(data).hexdigest()


def safe(name):
    """Whether a file from the internet may go here: only inside her own folder, and only the kinds she uses."""
    path = PurePosixPath(name)
    return (not path.is_absolute() and ".." not in path.parts and not set('\\:*?"<>|') & set(name)
            and path.suffix in {".py", ".txt", ".md", ".png", ".ico", ".wav", ".bat", ".ps1"})


def fetch(address):
    response = requests.get(address, timeout=30)
    response.raise_for_status()
    return response.content


def find_new(folder=FOLDER):
    """What changed since last time, as (the new list, {name: contents})."""
    known = json.loads((folder / "files.json").read_text(encoding="utf-8"))
    newest = json.loads(fetch(known["from"] + "files.json"))
    new = {}
    if newest.get("version", 0) <= known.get("version", 0):  # GitHub shows old files for a few minutes after a change
        return newest, new
    for name, wanted in newest["files"].items():
        if not safe(name):
            raise ValueError(f"{name} doesn't belong here")
        file, before = folder / name, known["files"].get(name)
        here = print_of(file.read_bytes()) if file.exists() else None
        if here == wanted or before == wanted or here != before:  # up to date, or you changed or deleted it
            continue
        data = fetch(known["from"] + requests.utils.quote(name))
        if print_of(data) != wanted:
            raise ValueError(f"{name} didn't arrive properly")
        new[name] = data
    newest["from"] = known["from"]
    return newest, new


def get_other(folder, who):
    """Get Nicole or Noelle ("nicole", "noelle") for the first time. The folder only appears once everything is there."""
    base = json.loads((FOLDER / "files.json").read_text(encoding="utf-8"))["from"].rstrip("/").rsplit("/", 1)[0] + f"/{who}/"
    listed = json.loads(fetch(base + "files.json"))
    listed["from"] = base
    if not all(map(safe, listed["files"])):
        raise ValueError("there is a file that doesn't belong here")
    with ThreadPoolExecutor(8) as several:
        files = dict(zip(listed["files"], several.map(lambda name: fetch(base + requests.utils.quote(name)), listed["files"])))
    for name, data in files.items():
        if print_of(data) != listed["files"][name]:
            raise ValueError(f"{name} didn't arrive properly")
    put(listed, files, folder.with_name(folder.name + ".part"))
    folder.with_name(folder.name + ".part").rename(folder)


def try_out(new, folder=FOLDER):
    """Load the new code in a copy. Raises an error if it doesn't work."""
    python = [str(Path(sys.executable).with_name("python.exe"))]
    quiet = {"capture_output": True, "text": True, "creationflags": subprocess.CREATE_NO_WINDOW}
    with tempfile.TemporaryDirectory() as copy:
        for file in folder.glob("*.py"):
            (Path(copy) / file.name).write_bytes(file.read_bytes())
        for name, data in new.items():
            if "/" not in name:
                (Path(copy) / name).write_bytes(data)
        if "requirements.txt" in new:
            done = subprocess.run(python + ["-m", "pip", "install", "-q", "--disable-pip-version-check", "-r", "requirements.txt"],
                                  cwd=copy, timeout=1800, **quiet)
            if done.returncode:
                raise RuntimeError("a part she needs couldn't be installed")
        done = subprocess.run(python + ["-B", "-c", "import tray, update, hey_claude"], cwd=copy, timeout=180, **quiet)
        if done.returncode:
            raise RuntimeError((done.stderr.strip().splitlines() or ["the new code doesn't load"])[-1])


def put(newest, new, folder=FOLDER):
    for name, data in new.items():
        file = folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        fresh = file.with_name(file.name + ".new")
        fresh.write_bytes(data)
        fresh.replace(file)
    (folder / "files.json").write_text(json.dumps(newest, indent=1), encoding="utf-8")


class Updates:
    def __init__(self, music, icon):
        self.music, self.icon = music, icon
        if UPDATE and (FOLDER / "files.json").exists():
            threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        wait = FIRST
        while True:
            for _ in range(wait):
                time.sleep(1)
                if self.music.replaced:
                    return
            wait = EVERY
            try:
                self.look()
            except (requests.RequestException, OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
                print(f"   Couldn't update: {type(error).__name__}: {error}")
                wait = 900  # GitHub may still be handing out a mix of old and new files

    def look(self):
        newest, new = find_new()
        if not new:
            return
        try_out(new)
        if self.music.replaced:
            return
        put(newest, new)
        print(f"(Updated: {', '.join(new)})")
        if "requirements.txt" in new:
            import os
            data = Path(os.environ.get("HEY_CLAUDE_HOME") or Path.home() / ".hey-claude")
            (data / "installed.txt").write_bytes(new["requirements.txt"])
        if NEEDS_RESTART & set(new):
            print("   She uses it the next time she starts.")
        elif any(name.endswith((".py", ".png", ".wav")) for name in new):
            self.icon.update.set()
