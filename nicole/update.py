"""Loads changed code while Nicole keeps running. Her speech engines, her icon and the YouTube Music window stay as they are.

update.ps1 asks for it, and so does "Load changes" in her menu. Changes to tray.py, this file, or requirements.txt need a restart."""
import importlib
import sys
import time
from pathlib import Path

FOLDER = Path(__file__).parent
STAYS = {"tray", "update"}


class Wanted(Exception):
    """Raised while she waits for her name, to make room for the new code."""


def ours():
    return {name: module for name, module in sys.modules.items()
            if name not in STAYS | {"__main__"} and Path(getattr(module, "__file__", None) or "?").parent == FOLDER}


def load():
    """Returns the new hey_claude module, or None if something is wrong with it. The old code then stays."""
    began, old = time.time(), ours()
    try:
        for file in FOLDER.glob("*.py"):
            compile(file.read_text(encoding="utf-8"), str(file), "exec")
        for name in old:
            del sys.modules[name]
        importlib.invalidate_caches()
        new = importlib.import_module("hey_claude")
    except Exception as error:
        for name in ours():
            del sys.modules[name]
        sys.modules.update(old)
        print(f"   Couldn't load the changes, so nothing changed: {type(error).__name__}: {error}")
        return None
    print(f"(Loaded the changes in {time.time() - began:.1f} seconds.)")
    return new
