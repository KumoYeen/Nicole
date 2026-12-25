"""Works with the Nutty Audiobooks app on this PC: "what chapter am I on in Shadow Slave?", "play Shadow Slave", "pause my book".

The app keeps your place in each book in a file, and takes requests when it is started again with --play or --pause."""
import difflib
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import quote

PLACES = Path(os.environ.get("APPDATA", "")) / "Nutty Audiobooks" / "places.json"
SHORTCUT = PLACES.parent.parent / "Microsoft/Windows/Start Menu/Programs/Nutty Audiobooks.lnk"
CLOSE_ENOUGH = 0.72  # how alike a spoken title and a book's name must be

CHAPTER = re.compile(r"\b(?:what|which|wat)(?:'s| is)?(?: the)? (?:chapter|part)\b.*?\b(?:am i|i'm|i am|was i|did i|i was|my)\b"
                     r"(?:.*?\b(?:in|of|for|with|listening to|reading)\b (?P<book>.+))?", re.I)
CHAPTER_OF = re.compile(r"\b(?:what|which) (?:chapter|part) (?:of|in) (?P<book>.+?) (?:am i|i am|i'm|was i|i was)\b", re.I)
PLACE = re.compile(r"\bwhere (?:am i|was i|i am|i was|did i (?:leave off|stop|get to))(?: at| up to)? (?:in|on|with) (?P<book>.+)", re.I)
THIS_ONE = re.compile(r"^(?:(?:the|my|this|that) )?(?:audio ?)?(?:book|one|it|this|that|nutty)?(?: (?:right )?now)?$", re.I)


BOOK = r"(?:audio ?books?|books?|nutty(?: audio ?books?)?|nuddy|nutti)"
PLAY = re.compile(r"(?:play|start|resume|continue|read|listen to|put on|open)(?: me)?(?: reading| playing| listening to)? (?P<book>.+)", re.I)
PAUSE = re.compile(rf"(?:pause|stop)(?: playing| reading)? (?:my |the |this )?{BOOK}", re.I)


def simple(name):
    return " ".join(re.sub(r"[^\w\s]", " ", name.lower().replace("&", " and ")).split())


def known(file=PLACES):
    """The books played on this PC, and the place in each."""
    try:
        return json.loads(file.read_text(encoding="utf-8"))["books"]
    except (OSError, ValueError, KeyError):
        return {}


def app_state(file=PLACES):
    """What the app wrote about itself: what it can do, and the book that is playing."""
    try:
        return json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def playing(file=PLACES):
    """The book that is playing right now, or None."""
    state = app_state(file)
    book = state.get("playing")
    # The app writes every half minute while it plays, so an older note is from before it was closed.
    at = state.get("books", {}).get(book, {}).get("at", 0) / 1000
    return book if book and time.time() - at < 50 else None


def tell_app(request):
    os.startfile(SHORTCUT, arguments=f"{request} --background")


def control(text, file=PLACES, tell=tell_app):
    """Play or pause an audiobook. Returns (what to say, whether it's worth saying, "play", "pause" or None), or None if it's about
    something else, such as a song."""
    text = re.sub(r"^\W*(?:please|can you|could you|would you)[, ]+|[, ]+please$", "", text.strip().rstrip("?.! "), flags=re.I)
    state, pause = app_state(file), PAUSE.fullmatch(text)
    asked = PLAY.fullmatch(text)
    if not pause and not asked:
        return None
    books = state.get("books", {})
    book = None
    if asked:
        wanted = asked["book"]
        named = re.sub(rf"\s+(?:(?:on|in|from|with) (?:the |my )?)?{BOOK}(?: app)?$|^(?:my |the |an? )?(?:last )?{BOOK}(?! of\b)(?: (?:called|named))?(?:\s+|$)", "", wanted, flags=re.I).strip()
        about_books = named != wanted
        if re.search(r"\b(?:songs?|albums?|playlists?|music|spotify|soundtrack)\b| by ", wanted, re.I) and not re.search(r"audio|nutt|nudd", wanted, re.I):
            return None
        chapter = re.match(r"chapter [\w ]+?(?: (?:of|in|from) (.+))?$", named, re.I)
        if chapter and (about_books or chapter[1] and find(books, chapter[1])):
            return "I can only continue a book where you left off, not jump to a chapter.", True, None
        if not named or THIS_ONE.match(named):
            if not about_books:
                return None  # "play this"
            book = max(books, key=lambda name: books[name].get("at", 0), default=None)
        else:
            book = find(books, named)
            if book and not about_books:  # could be a song, so it has to be the book's name, nearly to the letter
                exact = max(difflib.SequenceMatcher(None, simple(named), name).ratio() for name in (simple(book), simple(book.split(":")[0])))
                book = book if exact >= 0.88 else None
            if not book and not about_books:
                return None
        if not books:
            return "I can't see your audiobooks yet. Play one in the Nutty app first.", True, None
        if not book:
            return f"I haven't seen you listen to {named} on this PC yet. Play it once in Nutty, then I can start it.", True, None
    if ("pause" if pause else "play") not in state.get("can", []):
        return "Your Nutty app needs its next update before I can do that.", True, None
    if asked and not books[book].get("link") and playing(file) != book and book != max(books, key=lambda name: books[name].get("at", 0)):
        return f"Open {book} once in Nutty, then I can start it.", True, None
    try:
        if not pause:
            before_playing()
        tell("--pause" if pause else f"--play={quote(book, safe='')}")
    except OSError as error:
        print(f"   {error}")
        return "I couldn't open the Nutty app.", True, None
    if pause:
        return "Paused your book", False, "pause"
    return f"{book}, {books[book].get('chapter') or books[book].get('part') or 'from where you left off'}", False, "play"


before_playing = lambda: None  # pauses the music, which this file knows nothing about
paused_here = False  # whether the last thing she paused was a book


def simple_control(text, tell=tell_app):
    """Just "pause" or "resume", when a book is what's playing. Returns whether it was about a book."""
    global paused_here
    said = re.sub(r"[^a-z ]", "", text.lower()).strip()
    if re.fullmatch(r"(?:pause|stop)(?: it| this| that)?", said) and playing() and "pause" in app_state().get("can", []):
        tell("--pause")
        paused_here = True
        return True
    if re.fullmatch(r"(?:resume|continue|unpause|play)(?: it)?", said) and paused_here:
        paused_here = False
        before_playing()
        tell("--play=")
        return True
    paused_here = False
    return False


def make_way():
    """Pause the book because a song is starting."""
    if playing() and "pause" in app_state().get("can", []):
        try:
            tell_app("--pause")
        except OSError as error:
            print(f"   {error}")


def listen_for(file=PLACES):
    """A sentence with the latest books in it, which helps the speech engine hear their names right."""
    books = known(file)
    latest = sorted(books, key=lambda name: books[name].get("at", 0), reverse=True)[:3]
    return "".join(f" What chapter am I on in {name.split(':')[0]}?" for name in latest)


def find(books, wanted):
    """The name of the book that sounds most like the one asked for, or None."""
    def alike(name):
        a, b = simple(wanted), simple(name)
        if a and re.search(rf"\b{re.escape(a)}\b", b):  # "Mistborn" for "Mistborn: The Final Empire"
            return 1.0
        return max(difflib.SequenceMatcher(None, a, part).ratio() for part in (b, simple(name.split(":")[0])))
    best = max(books, key=lambda name: (alike(name), books[name].get("at", 0)), default=None)
    return best if best and alike(best) >= CLOSE_ENOUGH else None


def answer(text, file=PLACES):
    """What to say, or None if this isn't a question about an audiobook."""
    text = text.strip().rstrip("?.! ")
    chapter = CHAPTER_OF.search(text) or CHAPTER.search(text)
    asked = chapter or PLACE.search(text)
    if not asked:
        return None
    wanted = re.sub(r"^(?:the )?(?:audio ?)?book (?=\w)|\s+(?:right now|now|please|on nutty)$", "",
                    (asked["book"] or "").strip(), flags=re.I)
    books = known(file)
    if THIS_ONE.match(wanted):
        book = max(books, key=lambda name: books[name].get("at", 0), default=None)
    else:
        book = find(books, wanted)
    if book:
        place = books[book]
        chapter_name = place.get("chapter") or ""
        if chapter_name:
            # "Chapter 2027: Godheart" sounds better with a pause
            return re.sub(r"^(\w+ [\w.]+)\s*[:–—-]\s*(?=\S)", r"\1, ", chapter_name).rstrip(".") + "."
        part = place.get("part") or ""
        if part and simple(part) != simple(book):
            return f"{part}. It doesn't say which chapter."
        return f"You're {round(place.get('t', 0) / 60)} minutes in, but it doesn't say which chapter."
    if not chapter:
        return None  # "where am I in ..." could be about anything
    if not books:
        return "I can't see your audiobooks yet. Play one in the Nutty app first."
    return f"I haven't seen you listen to {wanted} on this PC yet."
