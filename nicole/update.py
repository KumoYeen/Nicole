"""Loads changed code while Nicole keeps running. Her speech engines, her icon and the YouTube Music window stay as they are.

update.ps1 asks for it, and so does "Load changes" in her menu. Swapping between Nicole and Noelle is the same thing with
the other one's folder. listen() in hey_claude.py loads tray.py and this file again itself."""
import importlib
import sys
import time
from pathlib import Path

FOLDER = Path(__file__).parent
STAYS = {"tray", "update"}
going = None     # the folder of the one she is about to turn into
swapped = False  # True after a swap, "failed" if it didn't work


class Wanted(Exception):
    """Raised while she waits for her name, to make room for the new code."""


def ours():
    return {name: module for name, module in sys.modules.items()
            if name not in STAYS | {"__main__"} and Path(getattr(module, "__file__", None) or "?").parent == FOLDER}


def load():
    """Returns the new hey_claude module, or None if something is wrong with it. The old code then stays."""
    global going, swapped
    began, old, path = time.time(), ours(), list(sys.path)
    folder, going, swapped = going or FOLDER, None, bool(going)
    try:
        for file in folder.glob("*.py"):
            compile(file.read_text(encoding="utf-8"), str(file), "exec")
        for name in old:
            del sys.modules[name]
        sys.path[:] = [str(folder)] + [p for p in path if p and Path(p) not in (FOLDER, folder)]
        importlib.invalidate_caches()
        new = importlib.import_module("hey_claude")
    except Exception as error:
        for name in [name for name, module in sys.modules.items() if name not in STAYS | {"__main__"}
                     and Path(getattr(module, "__file__", None) or "?").parent in (FOLDER, folder)]:
            del sys.modules[name]
        sys.path[:], swapped = path, swapped and "failed"
        sys.modules.update(old)
        print(f"   Couldn't load the changes, so nothing changed: {type(error).__name__}: {error}")
        return None
    print(f"(Loaded the changes in {time.time() - began:.1f} seconds.)")
    return new
