"""Simple requests that go straight to Spotify, with no language model and no cost."""
import difflib
import re

from mix import split_album

FIXED = [
    (r"(pause|stop)( it| this| (the |this )?(music|song))?", "control", ("pause",)),
    (r"(resume|continue|unpause|play)( it| (the )?music)?", "control", ("resume",)),
    (r"(skip|next)( it| this| (the |this )?(song|track|one))?", "control", ("next",)),
    (r"(go back|previous|last)( (a |the )?(song|track|one))?", "control", ("previous",)),
    (r"(turn (it|the music|the volume) up|turn up the (music|volume)|volume up|louder)( a (bit|little))?",
     "volume", ("increase", 15)),
    (r"(turn (it|the music|the volume) down|turn down the (music|volume)|volume down|quieter)( a (bit|little))?",
     "volume", ("decrease", 15)),
    (r"(i )?(really )?(like|love|save|heart|favou?rite) (this|that|the)( (song|track|one))?"
     r"|(add|save) (this|that|it)( (song|track|one))? to (my )?(liked|likes|library|favou?rites)( songs)?",
     "like_song", ()),
    (r"(open|show|sign (me )?in ?to|log (me )?in ?to)( me)?( the| my)? ?(you ?tube|yt) music( window)?", "show_youtube", ()),
    (r"(play|put on) (my )?((liked|saved) (songs|music)|likes)", "play", ("liked_songs", "", "")),
    (r"(play|put on) (my )?(you ?tube|yt)( music)? (likes|(liked|saved) (songs|music))", "play", ("liked_songs", "", "on YouTube")),
]


ONE_WORD = ["pause", "stop", "resume", "continue", "play", "skip", "next", "previous", "louder", "quieter"]


def parse(text):
    """Return (action, arguments) for a simple request, or None if it needs some thought."""
    text = re.sub(r"[.!?]+$", "", text.strip())
    text = re.sub(r"^((hey|okay|ok) ((?:noel(?:le?)?|no[ëe]lle?|nowell|no[ -]elle?)(?:['’]s(?=\W+(?:over|play\b|stop\b|pause\b|skip\b|next\b)))?)|please|can you|could you)[, ]+", "", text, flags=re.I)
    text = re.sub(r"[, ]+please$", "", text, flags=re.I)
    text = re.sub(r"^(?:played|plays|playing) (?=\S)", "play ", text, flags=re.I)  # how "play" is often misheard

    if " " not in text:  # a single short word is easily misheard ("haus" for "pause")
        text = (difflib.get_close_matches(text.lower(), ONE_WORD, 1, 0.6) or [text])[0]

    for pattern, action, arguments in FIXED:
        if re.fullmatch(pattern, text, re.I):
            return action, arguments
    if found := re.fullmatch(r"(?:set )?(?:the )?volume (?:to |at )?(\d+)(?: ?%| percent)?", text, re.I):
        return "volume", ("set", int(found[1]))
    if found := re.fullmatch(r"(?:queue|cue)(?: up)? (.+)", text, re.I):
        return "queue", (found[1], "")

    if re.fullmatch(r"(?:always )?(?:mix it up|mix (?:up )?(?:my |the )?(?:songs|music)|(?:play|go on with|continue with) (?:similar songs|songs like it)(?: after(?:wards)?| next)?)|(?:re)?connect (?:to )?spotify(?: again)?", text, re.I):
        return "mix_songs", ()
    if found := re.fullmatch(r"(always|never|don'?t always|stop always|stop) play(?:ing)? (.+)", text, re.I):
        name, _, album = split_album(found[2])
        if album:
            name = "" if re.fullmatch(r"(?:this|that|it)(?: (?:song|track|one))?", name, re.I) else re.sub(r"^(?:the )?song ", "", name, flags=re.I)
            return "keep_album", (name, found[1].lower() == "always")

    found = re.fullmatch(r"(?:play|put on) (.+)", text, re.I)
    if not found:
        return None
    wanted = found[1]
    youtube = re.search(r"[, ]+(?:on|from|in|using|with) (?:you ?tube|yt)(?: music)?$", wanted, re.I)
    if youtube:
        request = parse("play " + wanted[:youtube.start()])
        return request and (request[0], (*request[1][:2], (request[1][2] + " on YouTube").strip()))
    if split_album(wanted)[2] and not re.match(r"(?:something|anything|that|this|it|another|the same)\b", wanted, re.I):
        return "play", ("song", re.sub(r"^(?:the |a )?song ", "", wanted, flags=re.I), "")
    if re.match(r"(something|anything|that|this|it|another|the same)\b", wanted, re.I):
        return None  # needs some thought
    if found := re.fullmatch(r"(?:my |the |a )?(.+?) playlist", wanted, re.I):
        return "play", ("playlist", found[1], "")
    if re.match(r"(?:the |a )?song ", wanted, re.I):
        return "play", ("song", re.sub(r"^(the |a )?song ", "", wanted, flags=re.I), "")
    # "the (full) album X", "the (full) X album by Y", "all of X", "the whole X"
    for pattern in (r"(?:all of )?(?:the )?(?:(?:full|whole|entire|complete) )?(?:album|EP)(?: called)? (.+)()",
                    r"(?:all of )?(?:the )?(?:(?:full|whole|entire|complete) )?(.+?),? (?:the )?(?:full )?(?:album|EP)((?: by .+)?)",
                    r"(?:all of|(?:the )?(?:full|whole|entire|complete)) (.+)()"):
        if found := re.fullmatch(pattern, wanted, re.I):
            return "play", ("album", found[1] + found[2], "")
    if found := re.fullmatch(r"(?:some |any )?(?:songs?|music|stuff) by (.+)|some (.+)", wanted, re.I):
        return "play", ("artist", found[1] or found[2], "")
    return "play", ("track", wanted, "")


def asks_whats_playing(text):
    this = r"(?:this|that|it)(?: (?:song|track|one|music))?|the (?:song|track|artist|singer)|this (?:artist|singer|band)"
    return bool(re.fullmatch(
        rf"(?:(?:hey|okay|ok|and|so)[, ]+)?(?:(?:what(?:'s|s| is)?|which)(?: (?:song|track|music))?(?: is|'s)? (?:this|that|(?:currently |now )?playing|on)(?: (?:song|track))?(?: right now| now| currently)?"
        rf"|what(?:'s| is) (?:the name of )?(?:{this})(?: called)?|who(?:'s| is) (?:{this}|singing|playing)(?: by)?(?: this| that)?(?: right now)?"
        rf"|who (?:sings|made|is singing|wrote|plays) (?:this|that|it)(?: (?:song|track|one))?|what am I listening to)[ ?.!]*", text.strip(), re.I))


def run(spotify, text):
    """Do a simple request. Returns what happened, or None if it isn't a simple request."""
    request = parse(text)
    if not request:
        return None
    action, arguments = request
    return getattr(spotify, action)(*arguments)
