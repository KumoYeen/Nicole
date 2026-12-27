"""The theme of every JoJo: "play Jotaro's theme" plays the right song, and she calls it that too.

Your own names in "Song names.txt" go before these."""
import re

from liked import simplify

KANNO, MATSUO, IWASAKI = ("Yugo Kanno", "菅野祐悟"), ("Hayato Matsuo", "松尾早人"), ("Taku Iwasaki", "岩崎琢")
# (who, part): name of the theme, titles it goes by, composer, song, album, cover
THEMES = {
    ("jonathan", 1): ("Jonathan's theme", ["Fukutsu Musinno Sakebi", "Fukutsu Mushin no Sakebi", "不屈～無心の叫び～"], MATSUO,
                      "5T26HRrGL23wI7QgMCpqqp", "5sDIScxAtWCV3Ehsn5cUPm", "ab67616d00001e02b0077e0b68c0ff3d0c6f6a6f"),
    ("joseph", 2): ("Joseph's theme", ["Overdrive"], IWASAKI,
                    "3NbcxD3uC4aDsv87lwK1WM", "0BcV1ohbg8vy1hvA6eHCjW", "ab67616d00001e025baaac94e0de2cbec4341d23"),
    ("jotaro", 3): ("Jotaro's theme", ["Stardust Crusaders", "スターダストクルセイダース"], KANNO,
                    "1xsExFad0m5ikHaejXZrcA", "0eF8omWNFE3HQEcKoZZhDC", "ab67616d00001e020f391ecc755fda7734f42342"),
    ("joseph", 3): ("Joseph's Part 3 theme", ["Murasakino Ibara", "紫の茨", "紫の茨 - Murasakino Ibara"], KANNO,
                    "0hMSk2RPsAMrO9jFgt3Vds", "0eF8omWNFE3HQEcKoZZhDC", "ab67616d00001e020f391ecc755fda7734f42342"),
    ("josuke", 4): ("Josuke's theme", ["Diamond is unbreakable - Main Theme", "ダイヤモンドは砕けない～メインテーマ～"], KANNO,
                    "6GqMQUzxuTG88y5WZ0HYLr", "047NzKZzhHtLaaedoKi0Cy", "ab67616d00001e027990f7da4ae5c7b36c612afe"),
    ("jotaro", 4): ("Jotaro's Part 4 theme", ["Arawareta Hoshikuzuno Otoko", "現れた星屑の男"], KANNO,
                    "101NOsr5BNynnaUiY21P7C", "047NzKZzhHtLaaedoKi0Cy", "ab67616d00001e027990f7da4ae5c7b36c612afe"),
    ("giorno", 5): ("Giorno's theme", ["il vento d'oro"], KANNO,
                    "17VP4tofJ3evJbtY8Tk1Qi", "0SLGYonJPgxa7qRDxqtraX", "ab67616d00001e02ee07b239264db04dcf5148cd"),
    ("jolyne", 6): ("Jolyne's theme", ["Theme of Stone Ocean"], KANNO,
                    "3puQsyxs4ZCgCzt8GQHpNW", "59jHnSsQJNpDH0emUDfPXR", "ab67616d00001e02504e2780cf40126485a026f0"),
    ("johnny", 7): ("Johnny's theme", ["Dance with STEEL BALL RUN"], KANNO,
                    "2Q0fRmDT1rIzDYvpwhLAXW", "7LXHxxGwVvipH6b2pyTdmS", "ab67616d00001e02985d7c9e79abdceb3796bdb5"),
}
HINT = " Jotaro, Josuke, Giorno, Jolyne, Johnny."  # words for the speech engine to expect

# How the names come out when they are heard. "theme" can be misheard too, but only behind a name that is JoJo for sure.
WHO = {"jotaro": r"jotaro|jotro|jodero|jotarro|jotarou|joe ?taro|jo taro", "josuke": r"josuke|joske|joska|joskay|joe ?s(?:u|oo)?kay|joe ?ska|joe ?suke|jo suke",
       "giorno": r"giorno|jiorno|jorno|georno|georgno|gior no|journo", "jolyne": r"jolyne|jolene|joleen|joline|jolynn?|jolin|jolyon|jo ?lyn",
       "jonathan": r"jonathan|johnathan|jonathon", "joseph": r"joseph|josef", "johnny": r"johnny|johnnie|jonny"}
SURE = "jotaro", "josuke", "giorno", "jolyne"
THEME, MISHEARD = r"themes?(?: songs?| music)?", r"s?teams?|steams?|s?teens?|scenes?|seams?|seems?|theems?|themed|names?|them|things?|thin|beams?|dreams?|memes?|seen|fee?ms?|deems?|fiends?"
NUMBERS = dict(one=1, two=2, to=2, too=2, three=3, four=4, five=5, six=6, seven=7, eight=8, nine=9, **{"for": 4})
SEASONS = {"phantom blood": 1, "battle tendency": 2, "stardust crusaders": 3, "diamond is unbreakable": 4, "golden wind": 5, "vento aureo": 5,
           "stone ocean": 6, "steel ball run": 7, "jojolion": 8}
EXTRA = r"\b(?:(?:the|from|in|of|for|ost|anime|jojos? bizarre adventures?|jojos?)\b|(?:joestar|kujo|higashikata|giovanna|cujoh|kujoh)(?=s?\b))"


def asked(name):
    """Who a request such as "Jotaro's Part 4 theme" is about, as (who, part), or None. The part is None when it wasn't said."""
    text, part = simplify(name), None
    if found := re.search(rf"\bpart (\d|{'|'.join(NUMBERS)})s?\b", text):
        part, text = int(NUMBERS.get(found[1], found[1])), text[:found.start()] + text[found.end():]
    for season, number in SEASONS.items():
        if re.search(rf"\b{season}\b", text):
            part, text = part or number, re.sub(rf"\b{season}\b", "", text)
    if re.search(r"\bold (?=joseph)", text):
        part, text = part or 3, text.replace("old ", "")
    text = " ".join(re.sub(EXTRA, " ", text).split())
    for who, heard in WHO.items():
        theme = f"(?:{THEME}|{MISHEARD})" if who in SURE else THEME
        if re.fullmatch(rf"(?:{heard}) ?s? {theme}|{THEME} (?:{heard})", text):
            return who, part
    return None


def not_jolyne(name):
    """Since she expects "Jolyne" now, the song "Jolene" can come out that way."""
    return re.sub(r"^jolyne(?=$| by )", "Jolene", name, flags=re.I)


def find(name, artist=""):
    """The song for a request such as "Jotaro's theme", or None."""
    who = asked(name)
    if not who or artist and simplify(artist) not in {simplify(a) for a in KANNO + MATSUO + IWASAKI}:
        return None
    part = who[1] or min(part for one, part in THEMES if one == who[0])
    if (who[0], part) not in THEMES:
        return None
    _, titles, composer, song, album, cover = THEMES[who[0], part]
    return {"name": titles[0], "uri": f"spotify:track:{song}", "artists": [{"name": composer[0]}],
            "album": {"uri": f"spotify:album:{album}", "name": "", "images": [{"url": f"https://i.scdn.co/image/{cover}"}]}}


def theme_of(song):
    """What to call a song: "Jotaro's theme", or None if it isn't one. Spotify may write the title in Japanese, or both ways."""
    title, singers = simplify(song.get("name") or ""), {simplify(a["name"]) for a in song.get("artists") or []}
    for theme, titles, composer, track, *_ in THEMES.values():
        if song.get("uri") == f"spotify:track:{track}":
            return theme
        if singers & {simplify(c) for c in composer} and any(title == simplify(t) or title.endswith(" " + simplify(t)) for t in titles):
            return theme
    return None
