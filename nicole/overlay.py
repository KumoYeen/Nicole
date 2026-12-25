"""A glass bubble in the top right corner of the main screen, which opens to show a response.

It appears, changes and disappears through green blocks, like Nicole's nanites in the comics.

It never takes keyboard focus.

While the bar is visible, it reads the bit of screen behind itself many times a second, then blurs, bends and
tints it to look like glass. Those pixels stay in memory and are never saved or sent anywhere.
"""
import collections
import ctypes
import io
import math
import queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import requests
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from behind import Behind

# ---- look (sizes are for a 100% scaled screen) ----
WIDTH, HEIGHT, MARGIN = 420, 68, 14  # WIDTH is the most it opens; short messages open less
BLOCK = 5.55          # size of the nanite blocks: 16 in the mock-up, which is drawn 2.9 times as big
APPEAR, SWAP, OPEN, VANISH = 0.55, 0.35, 0.5, 0.7  # how long each block effect takes, in seconds
GREENS = np.array([(98, 184, 31), (143, 240, 77), (221, 255, 201)], np.float32) / 255  # blue, green, red
STAY = 2.5            # seconds a message stays after its last word
GREETING, GREETING_WIDTH = "What can I help you with?", 330
# The wave that moves with your voice. For Siri's own colours: (40, 120, 255), (255, 45, 85), (50, 215, 130)
WAVE = np.array([(20, 190, 95), (150, 240, 60), (30, 200, 215)], np.float32) / 255  # red, green, blue
CRACK = Path(__file__).parent / "pictures" / "crack.png"  # its four steps, side by side
CRACK_SIZE, CRACK_STEPS = 2, (0.0, 0.1, 0.2, 0.32)  # how much larger than the picture, and when each step shows
GLITCH, GLITCH_BLOCK, GLITCH_SWAP = 1.0, 5.55, 0.2  # how strong: 0.5 is light, 1.8 is wild; block size; seconds
GLITCH_COLOURS = np.array([(98, 184, 31), (143, 240, 77), (221, 255, 201)], np.float32) / 255  # blue, green, red
WORD = 0.16           # seconds a word of a song line takes to scroll in
LINE = 18             # height of a line in a scrolling message
SPRAY = 64, 52        # room to the left of the bar and below it for loose blocks
BLUR = 3.0            # how frosted the glass is
BEND, BEND_AREA = 16, 20  # how strongly, and how far in, the edges bend what's behind
TINT = (24, 22, 24)
TINT_ON_DARK, TINT_ON_LIGHT = 0.22, 0.62  # more tint over bright windows, so the text stays readable
FACES = Path(__file__).parent / "faces"  # happy, wink, worried and wonder.png; without them, a star is drawn
ICON_SIZE, SWAY = 64, 4  # SWAY is how many degrees it tilts while listening or thinking
ORANGE = (240, 138, 104)
SHADOW = 18           # room around the bar for its shadow

user32, gdi32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
H, I = wintypes.HANDLE, ctypes.c_int
for function, result, arguments in (
        (user32.GetDC, H, [H]),
        (user32.CreateWindowExW, H, [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD] + [I] * 4 + [H] * 4),
        (user32.SetWindowPos, wintypes.BOOL, [H, H] + [I] * 4 + [wintypes.UINT]),
        (user32.UpdateLayeredWindow, wintypes.BOOL, [H, H, ctypes.c_void_p, ctypes.c_void_p, H, ctypes.c_void_p,
                                                     wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]),
        (gdi32.CreateCompatibleDC, H, [H]), (gdi32.SelectObject, H, [H, H]),
        (gdi32.CreateDIBSection, H, [H, ctypes.c_void_p, wintypes.UINT, ctypes.c_void_p, H, wintypes.DWORD]),
        (gdi32.BitBlt, wintypes.BOOL, [H, I, I, I, I, H, I, I, wintypes.DWORD])):
    function.restype, function.argtypes = result, arguments


class Bitmap:
    """A Windows bitmap whose pixels are also a numpy array (height, width, BGRA)."""

    def __init__(self, width, height):
        header = (ctypes.c_int32 * 10)(40, width, -height, 1 | 32 << 16)
        bits = ctypes.c_void_p()
        self.dc = gdi32.CreateCompatibleDC(None)
        gdi32.SelectObject(self.dc, gdi32.CreateDIBSection(self.dc, header, 0, ctypes.byref(bits), None, 0))
        buffer = (ctypes.c_uint8 * (width * height * 4)).from_address(bits.value)
        self.pixels = np.frombuffer(buffer, np.uint8).reshape(height, width, 4)


class Overlay:
    def __init__(self, guest=None):
        self.guest = {"guest": guest} if guest else {}  # Noelle's face, when she is about to turn into Nicole
        self.jobs = queue.Queue()
        self.look, self.closed = None, False
        self.casual = False  # whether what's on screen may make way for a song line; "line" when it is one
        self.kept, self.glitch = (None, None), None
        self.cracked, self.calm = None, False  # when the bar cracked, and whether it just fades, without blocks
        self.heard = collections.deque(maxlen=40)  # how loud it was, and when to show that
        self.spoken = {}  # when each word of the message is spoken, by its number
        self.spoken_until = 0.0
        threading.Thread(target=self._run, daemon=True).start()

    def close(self):
        """Take the bar away for good, to make room for a new one."""
        self.closed = True

    def crack(self):
        """Crack the glass, for the Thorn Ring."""
        self.cracked = time.perf_counter()

    def bubble(self, face="happy"):
        """Open with a wave that moves with your voice, while listening."""
        self.casual = False
        self.jobs.put(("listen", face))

    def hear(self, block):
        """Move the wave with this bit of sound from the microphone. Safe to call all the time."""
        if self.look and self.look.wave:
            now = time.perf_counter()
            for i, part in enumerate(np.array_split(block, 4)):
                self.heard.append((now + i * len(block) / 4 / 16000, float(np.sqrt(np.mean(part ** 2)))))

    def think(self):
        """Show just her face in a round bubble, while working on a request."""
        self.casual = False
        self.jobs.put("wonder")

    def show(self, title, subtitle="", art_url=None, seconds=6, face="happy", casual=False, words=None, glitch=None):
        """Open to show a message. It closes again after the given number of seconds.

        A cover image takes the place of her face. With words, the times at which each word of the title is heard
        (as in time.perf_counter), they scroll by one at a time. With glitch, the time the song ends, they break up instead. That can also be
        (time, how strong, picture): then the picture takes the place of her face, and jumps with each word."""
        art = self.cover(art_url)
        if isinstance(glitch, tuple) and glitch[2]:
            face = glitch[2].name
            self.faces[face] = self.faces.get(face) or self._load_face(glitch[2])
        self.spoken, self.spoken_until, self.casual = {}, 0.0, casual
        self.jobs.put((title, subtitle, art, seconds, face, self.spoken, words, glitch))

    def cover(self, address):
        """A cover, which is kept in case the next song is from the same album. None if it can't be had."""
        if address and address != self.kept[0]:
            try:
                self.kept = address, Image.open(io.BytesIO(requests.get(address, timeout=5).content)).convert("RGB")
            except (requests.RequestException, OSError):
                return None  # no cover is fine
        return self.kept[1] if address else None

    def follow(self, word, starts, end):
        """Scroll a long message along with the voice. Voice.say calls this for each sentence."""
        self.spoken.update(enumerate(starts, word))
        self.spoken_until = end

    def hide(self):
        self.jobs.put(None)

    # ---- everything below runs on the window's own thread ----

    def _run(self):
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        # Smooth movement matters more than the speech engines, which use every processor core while she answers.
        kernel32 = ctypes.windll.kernel32
        kernel32.SetThreadPriority(wintypes.HANDLE(kernel32.GetCurrentThread()), 2)
        ctypes.windll.winmm.timeBeginPeriod(1)  # Windows timers are 16 ms apart otherwise
        self.scale = user32.GetDpiForSystem() / 96
        self.w, self.h, self.pad = self._px(WIDTH), self._px(HEIGHT), self._px(SHADOW)
        self.full = (self.w + 2 * self.pad, self.h + 2 * self.pad)
        area = wintypes.RECT()
        user32.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0)  # screen without the taskbar
        self.x = area.right - self.w - self._px(MARGIN) - self.pad
        self.y = area.top + self._px(MARGIN) - self.pad

        self.spray = (self._px(SPRAY[0]), self._px(SPRAY[1]))
        self.size = (self.full[0] + self.spray[0], self.full[1] + self.spray[1])
        # Transparent, clicks pass through, never takes the keyboard, on top, not in the taskbar or Alt+Tab.
        self.window = user32.CreateWindowExW(0x80000 | 0x20 | 0x08000000 | 0x8 | 0x80, "Static", "Nicole", 0x80000000,
                                             self.x - self.spray[0], self.y, *self.size, None, None, None, None)
        # Sees the screen without the bar itself. If that doesn't work here, the glass uses one still picture.
        self.window_behind, self.try_again = None, 0.0
        self._watch_behind()

        self.screen = user32.GetDC(None)
        self.behind, self.output = Bitmap(*self.full), Bitmap(*self.size)
        self._prepare_glass()
        self.text = np.zeros((self.h, self.w, 4), np.float32)
        self.icon, self.job, self.hide_at = None, None, None
        files = list(FACES.glob("*.png"))
        with ThreadPoolExecutor(6) as several:  # one after the other takes over a second
            self.faces = dict(zip([file.stem for file in files], several.map(self._load_face, files))) | self.guest
        self._prepare_blocks()
        # What is on screen now, what it is changing from, and when that change began. None is an empty screen.
        self.look = self.old = self.sweep = None
        self.shown, self.scroll = False, None
        self.behind_now, self.blurred_at = None, 0.0
        note = wintypes.MSG()
        while True:
            began = time.perf_counter()
            if self.closed:
                if self.live:
                    self.window_behind.close()
                user32.DestroyWindow(self.window)
                return
            self._tick()
            while user32.PeekMessageW(ctypes.byref(note), None, 0, 0, 1):
                user32.DispatchMessageW(ctypes.byref(note))
            wait = 0.016 if self.sweep or self.look and (self.look.scroll or self.look.wave or self.look.ticker or self.glitch or self.cracked) else 0.033
            time.sleep(max(0.004, wait - (time.perf_counter() - began)))

    def _px(self, n):
        return round(n * self.scale)

    def _prepare_glass(self):
        """Work out once, for every pixel, how the pill's shape bends and lights it."""
        fw, fh = self.full
        yy, xx = np.mgrid[0:fh, 0:fw].astype(np.float32) + 0.5
        radius = self.h / 2
        # Distance to the pill's edge (negative inside), and the direction pointing out of it.
        dx = np.abs(xx - fw / 2) - (self.w / 2 - radius)
        side = np.sign(xx - fw / 2) * np.maximum(dx, 0)
        up = yy - fh / 2
        length = np.maximum(np.hypot(side, up), 1e-3)
        distance, nx, ny = length - radius, side / length, up / length
        self.mask = np.clip(0.5 - distance, 0, 1)[..., None]

        near_edge = np.clip(1 + distance / self._px(BEND_AREA), 0, 1) ** 2
        shift = near_edge * self._px(BEND)
        self.shift_x, self.shift_y = nx * shift, ny * shift
        self.xx, self.yy = xx, yy

        # Light from the top left, with a fainter reflection at the bottom right.
        facing = -(nx * 0.55 + ny * 0.83)
        rim = np.exp(-((distance + 1.1 * self.scale) / (0.9 * self.scale)) ** 2)
        glow = np.clip(1 + distance / self._px(12), 0, 1) ** 3
        light = rim * (0.18 + 0.62 * np.maximum(facing, 0) ** 1.5 + 0.34 * np.maximum(-facing, 0) ** 2)
        light += glow * 0.10 + 0.07 * np.clip(1 - (yy - self.pad) / (self.h * 0.55), 0, 1)
        self.light = np.clip(light, 0, 0.9)[..., None]

        shadow = Image.fromarray((self.mask[..., 0] * 255).astype(np.uint8)).filter(
            ImageFilter.GaussianBlur(self.pad / 3))
        shadow = np.roll(np.asarray(shadow, np.float32) / 255, self._px(3), axis=0)
        self.shadow = (shadow * 0.34)[..., None] * (1 - self.mask)

    def _prepare_blocks(self):
        """Lay a grid of blocks over the bar, starting from its right end."""
        fw, fh = self.full
        self.block = block = max(3, self._px(BLOCK))
        right = fw - self.pad
        across, down = (right - np.arange(fw) - 1) // block, np.arange(fh) // block
        self.columns, self.rows = across - across.min(), down
        self.block_x = right - (np.arange(across.min(), across.max() + 1) + 0.5) * block
        self.block_y = (np.arange(down.max() + 1) + 0.5) * block
        shape = (len(self.block_y), len(self.block_x))
        self.dice = np.random.default_rng(9).random((4, *shape)).astype(np.float32)
        self.green = GREENS[np.digitize(self.dice[0], (0.4, 0.8))]
        gap = ((right - np.arange(fw) - 1) % block == 0) | (np.arange(fh) % block == 0)[:, None]
        self.gap = np.where(gap, 0.25, 1).astype(np.float32)
        solid = np.concatenate([self.green, np.ones((*shape, 1), np.float32)], axis=2)
        self.green_picture = solid[np.ix_(self.rows, self.columns)]

    def _make_look(self, width, text=None, icon=None, face="happy", busy=False):
        """Cut the full-width pill's map down to this width: same round ends, less middle, right end fixed."""
        fw, fh = self.full
        cut, end = self.w - width, self.pad + self.h // 2
        columns = np.arange(fw)
        columns = np.where(columns < cut + end, np.maximum(columns - cut, 0), columns)
        # Which blocks the pill covers
        radius, left, right = self.h / 2, self.pad + cut, fw - self.pad
        dx = np.maximum(np.maximum(left + radius - self.block_x, self.block_x - (right - radius)), 0)
        covers = np.hypot(dx, self.block_y[:, None] - fh / 2) <= radius + self.block * 0.45
        start = max(left - self.pad, 0)  # nothing to draw further left
        used = columns[start:]
        from_x = np.clip(self.xx[:, start:] - self.shift_x[:, used], 0, fw - 1).astype(np.intp)
        from_y = np.clip(self.yy[:, start:] - self.shift_y[:, used], 0, fh - 1).astype(np.intp)
        return SimpleNamespace(
            width=width, left=left, start=start, text=text, icon=icon, face=face, busy=busy, covers=covers, scroll=None, wave=None, ticker=None,
            mask=self.mask[:, used], light=self.light[:, used], shadow=self.shadow[:, used],
            source=from_y * fw + from_x)

    def _tick(self):
        now = time.perf_counter()
        try:
            while True:
                self.job = (self.jobs.get_nowait(),)  # only the latest matters
        except queue.Empty:
            pass
        until = max(self.spoken_until, self.look.scroll.until if self.look and self.look.scroll else 0) + STAY
        if self.hide_at and now >= max(self.hide_at, until) and not self.job:
            self.job = (None,)
        if self.sweep and now - self.sweep.began > self.sweep.length + (0.12 if self.job else 0.45):
            self.sweep = self.old = None
        if self.job and not self.sweep:
            self._apply(self.job[0], now)
            self.job = None
        if self.look or self.sweep:
            self._draw(now)
            if not self.shown:
                self._show_window(True)
        elif self.shown:
            self._show_window(False)

    def _show_window(self, shown):
        """Show or hide it without taking the keyboard from what you're using."""
        self.shown = shown
        user32.SetWindowPos(self.window, H(-1), 0, 0, 0, 0, 0x1 | 0x2 | 0x10 | (0x40 if shown else 0x80))

    def _apply(self, job, now):
        """Start changing to a new look."""
        old, self.hide_at = self.look, None
        falling_apart = bool(self.glitch and old and (old.ticker or old.face == "guest") and self.casual is True and job)  # into the next song
        if falling_apart:
            self.glitch.left = now
        else:
            self.glitch = None
        if job is None:
            if not old:
                return
            new, length, way = None, VANISH, "vanish"
        else:
            if not old and not self.live:
                self._look_behind()
            if isinstance(job, tuple) and job[0] == "listen":
                if old and old.wave:
                    return
                new = self._make_look(self._px(GREETING_WIDTH), self._greeting(), face=job[1], busy=True)
                new.wave = SimpleNamespace(level=0.0, loudest=0.02, turn=0.0, drawn=now)
                self.heard.clear()
            elif isinstance(job, str):  # only her face
                if old and old.busy and old.face == job:
                    return
                new = self._make_look(self.h, face=job, busy=True)
            else:
                title, subtitle, art, seconds, face, spoken, words, glitch = job
                self.hide_at = now + seconds
                self._write(title, subtitle, art)
                ticker = self._prepare_words(title.split(), words) if words else None
                new = self._make_look(self.open_width, self.text, self.icon, face)
                new.ticker = ticker
                if ticker and glitch:
                    ends, power, picture = glitch if isinstance(glitch, tuple) else (glitch, 1, None)
                    ticker.glitch, ticker.beat = True, bool(picture)
                    self.glitch = SimpleNamespace(times=words, ends=ends, left=None, power=power, beat=bool(picture))
                elif glitch:
                    self.glitch = SimpleNamespace(times=[now], ends=glitch, left=None, power=1, beat=False)
                new.scroll = self.scroll
                if new.scroll:
                    new.scroll.spoken = spoken
            if not old:
                length, way = APPEAR, "up"
            elif old.width == new.width == self.h:
                length, way = SWAP, "mixed"
            else:
                length, way = OPEN, "left"
            if falling_apart:
                length, way = GLITCH_SWAP, "glitch"
        self.old, self.look = old, new
        # Both pictures are made once, so that every frame of the change only has to move blocks.
        behind = self.behind_now = self._blurred()
        self.sweep = SimpleNamespace(
            length=length, when=self._order(way, old, new) * length,
            before=self._compose(old, behind, now), after=self._compose(new, behind, now))
        self.sweep.began = time.perf_counter()

    def _order(self, way, old, new):
        """When each block changes, from 0 to 1."""
        left = min(look.left for look in (old, new) if look)
        right = self.full[0] - self.pad
        u = np.clip((right - self.block_x) / (right - left), 0, 1)[None, :]
        v = np.clip((self.block_y - self.pad) / self.h, 0, 1)[:, None]
        order = {"up": 1 - v + 0 * u, "left": u + 0 * v, "vanish": 1 - u * 0.7 - v * 0.3,
                 "mixed": np.abs(u - 0.5) + np.abs(v - 0.5), "glitch": self.dice[2]}[way]
        return np.clip(order, 0, 1) * 0.72 + self.dice[1] * 0.28

    def _watch_behind(self):
        try:
            self.window_behind = Behind(self.window, *self.full)
        except (OSError, AttributeError):
            self.try_again = time.perf_counter() + 0.25  # during a swap, the other one's bar still has it
        self.live = bool(self.window_behind)

    def _look_behind(self):
        if self.live:
            seen = self.window_behind.look(self.x, self.y)
            if seen is not None:
                self.behind.pixels[:] = seen
            return
        gdi32.BitBlt(self.behind.dc, 0, 0, *self.full, self.screen, self.x, self.y, 0x00CC0020)

    def _blurred(self):
        if not self.live and time.perf_counter() > self.try_again:
            self._watch_behind()
        if self.live:
            self._look_behind()
        picture = Image.fromarray(self.behind.pixels[..., :3]).filter(ImageFilter.GaussianBlur(BLUR * self.scale))
        return np.asarray(picture, np.float32).reshape(-1, 3) / 255

    def _draw(self, now):
        canvas = np.zeros((self.size[1], self.size[0], 4), np.float32)  # colours already multiplied by alpha
        bar = canvas[:self.full[1], self.spray[0]:]
        if self.sweep:
            if self.look and (self.look.wave or self.look.ticker):  # it already moves while it's appearing
                self.sweep.after = self._compose(self.look, self.behind_now, now)
            self._draw_sweep(canvas, bar, now)
        else:
            if not (self.look.scroll or self.look.wave or self.look.ticker) or now - self.blurred_at > 0.1:  # smooth scrolling matters more than what's behind
                self.behind_now, self.blurred_at = self._blurred(), now
            bar[:] = self._compose(self.look, self.behind_now, now)
        if self.look and self.look.busy and self.look.face == "wonder":
            self._draw_orbit(canvas, now)
        if self.glitch:
            self._break_up(canvas, now)

        self.output.pixels[:] = (np.clip(canvas, 0, 1) * 255).astype(np.uint8)
        size, origin = (ctypes.c_long * 2)(*self.size), (ctypes.c_long * 2)(0, 0)
        place = (ctypes.c_long * 2)(self.x - self.spray[0], self.y)
        blend = (ctypes.c_ubyte * 4)(0, 0, 255, 1)
        user32.UpdateLayeredWindow(self.window, None, place, size, self.output.dc, origin, 0, blend, 2)

    def _compose(self, look, behind, now):
        """Draw one look in full: glass, words, and her face or the cover."""
        picture = np.zeros((self.full[1], self.full[0], 4), np.float32)
        if look is None:
            return picture
        glass, mask = behind.take(look.source, axis=0), look.mask
        grey = glass.mean(axis=2, keepdims=True)
        glass = np.clip(grey + (glass - grey) * 1.35, 0, 1)  # richer colours, like thick glass
        brightness = float((grey * mask).sum() / mask.sum())
        tint = TINT_ON_DARK + (TINT_ON_LIGHT - TINT_ON_DARK) * brightness
        glass = glass * (1 - tint) + np.array(TINT[::-1], np.float32) / 255 * tint
        glass += (1 - glass) * look.light

        left = look.left - look.start
        inside = glass[self.pad:self.pad + self.h, left:left + look.width]
        if look.ticker:
            self._draw_words(inside, look.ticker, now)
        elif look.scroll:
            self._blend(inside, self._scrolled(look.scroll, now)[:, :look.width])
        elif look.text is not None:
            self._blend(inside, look.text[:, :look.width])
        if look.wave:
            self._draw_wave(inside, look.wave, now)
        logo = look.icon
        if logo is None:
            tilts = self.faces.get(look.face) or self.faces.get("happy")
            if tilts:
                logo = tilts[round((math.sin(now * 5) + 1) / 2 * (len(tilts) - 1)) if look.busy else len(tilts) // 2]
            else:
                logo = self._burst(self._px(30), (now * 1.6) % 1 if look.busy else 0)
        if look.ticker and look.ticker.beat and tilts:  # it jumps on every beat
            hit, side = self._beat(look.ticker.times, now)
            logo = self._popped(tilts[round((side * hit * 0.9 + 1) / 2 * (len(tilts) - 1))], 1 + 0.09 * hit)
        size, edge = logo.shape[0], (self.h - logo.shape[0]) // 2
        self._blend(inside[edge:edge + size, edge:edge + size], logo)
        if self.cracked and look.text is not None:
            self._draw_crack(inside, now)
            self._blend(inside, look.text[:, :look.width])  # still readable
        picture[:, look.start:, :3] = glass * mask
        picture[:, look.start:, 3:] = mask + look.shadow
        return picture

    def _draw_sweep(self, canvas, bar, now):
        """Change from the old look to the new one, block by block."""
        if self.calm:
            part = min(max((now - self.sweep.began) / 0.4, 0), 1) if self.old else 1
            before, after = (self._compose(look, self.behind_now, now) for look in (self.old, self.look))
            bar[:] = before * (1 - part) + after * part
            return
        age = now - self.sweep.began - self.sweep.when
        spread = lambda blocks: blocks.take(self.rows, axis=0).take(self.columns, axis=1)  # from blocks to pixels
        bar[:] = self.sweep.before
        np.copyto(bar, self.sweep.after, where=spread(age >= 0)[..., None])

        nothing = np.zeros_like(age, bool)
        before = self.old.covers if self.old else nothing
        after = self.look.covers if self.look else nothing
        arrives, leaves = after & ~before, before & ~after
        glow = np.where(before & after, 1 - np.abs(age) / 0.13, 0)
        glow = np.where(arrives & (age >= 0), 1 - age / 0.25, glow)
        glow = np.where(leaves & (age < 0), 1 + age / 0.12, glow)
        if self.glitch:  # the glitch does the work, so the blocks flip over with little green
            glow = glow * 0.2
        glow = (spread(np.clip(glow, 0, 1).astype(np.float32)) * self.gap)[..., None]
        bar *= 1 - glow
        bar += self.green_picture * glow

        block, unit = self.block, self.scale
        for row, column in zip(*np.nonzero(arrives & (age < 0) & (age > -0.3))):
            near = 1 - (-age[row, column] / 0.3) ** 3
            _, _, turn, far = self.dice[:, row, column]
            distance = (1 - near) * (38 + far * 70) * unit
            self._paint_block(canvas, self.block_x[column] + math.cos(turn * math.tau) * distance,
                              self.block_y[row] + (math.sin(turn * math.tau) * distance * 0.7 + (1 - near) * 24 * unit),
                              block * (0.45 + 0.55 * near), near * 0.95, self.green[row, column])
        for row, column in zip(*np.nonzero(leaves & (age >= 0) & (age < 0.45))):
            gone = age[row, column] / 0.45
            shade, _, turn, far = self.dice[:, row, column]
            self._paint_block(canvas, self.block_x[column] + (turn - 0.6) * 52 * gone * unit,
                              self.block_y[row] - ((14 + far * 52) * gone ** 2 - shade * 8 * gone) * unit,
                              block * (1 - 0.7 * gone), 1 - gone, self.green[row, column])

    def _draw_orbit(self, canvas, now):
        """A few blocks circle her while she thinks."""
        x, y = self.full[0] - self.pad - self.h / 2, self.full[1] / 2
        for i in range(16):
            shade, speed, far, size = self.dice[:, i % self.dice.shape[1], i % 7]
            angle, radius = now * (1.5 + speed * 0.8) + i * math.tau / 16, self.h / 2 + (4 + far * 7) * self.scale
            self._paint_block(canvas, x + math.cos(angle) * radius, y + math.sin(angle) * radius,
                              self.block * (0.35 + size * 0.35), 0.45 + 0.55 * shade, GREENS[i % 3])

    def _paint_block(self, canvas, x, y, size, strength, colour):
        """Paint a glowing square, given its middle in the bar's own coordinates."""
        x += self.spray[0]
        halo = ((size * 1.8, strength * 0.25),) if colour[2] > 0.5 else ()  # only the brightest ones glow
        for width, cover in (*halo, (size, strength)):
            top, left = max(round(y - width / 2), 0), max(round(x - width / 2), 0)
            bottom, right = round(y + width / 2), round(x + width / 2)
            if bottom > top and right > left:
                spot = canvas[top:bottom, left:right]
                spot *= 1 - cover
                spot += (colour[0] * cover, colour[1] * cover, colour[2] * cover, cover)

    @staticmethod
    def _blend(target, layer):
        cover = layer[..., 3:]
        target[:] = target * (1 - cover) + layer[..., :3] * cover

    @staticmethod
    def _to_layer(image):
        return np.asarray(image, np.float32)[..., [2, 1, 0, 3]] / 255

    def _load_face(self, file):
        """Prepare a face at each tilt, cut to the round shape of the bubble."""
        tilts = []
        try:
            face = Image.open(file).convert("RGBA")
        except OSError:
            return tilts
        size = self._px(ICON_SIZE)
        big = size * 4
        face = face.resize((big, big), Image.LANCZOS)
        circle = Image.new("L", (big, big), 0)
        ImageDraw.Draw(circle).ellipse((0, 0, big - 1, big - 1), fill=255)
        for step in range(-12, 13):
            tilted = face.rotate(SWAY * step / 12, Image.BICUBIC, center=(big / 2, big))
            tilted.putalpha(ImageChops.multiply(tilted.getchannel("A"), circle))
            tilts.append(self._to_layer(tilted.resize((size, size), Image.LANCZOS)))
        return tilts

    def _burst(self, size, turn):
        big = size * 3
        image = Image.new("RGBA", (big, big), ORANGE + (0,))
        draw = ImageDraw.Draw(image)
        for ray in range(12):
            angle = math.tau * (ray + turn * 2) / 12
            length = big * (0.46 if ray % 2 else 0.38)
            draw.line([(big / 2, big / 2), (big / 2 + math.cos(angle) * length, big / 2 + math.sin(angle) * length)],
                      fill=ORANGE + (255,), width=round(big * 0.06))
        return self._to_layer(image.resize((size, size), Image.LANCZOS))

    def _greeting(self):
        """The words above the wave."""
        words = Image.new("L", (self.w, self.h), 0)
        middle = (self._px(74) + self._px(GREETING_WIDTH - 28)) / 2
        ImageDraw.Draw(words).text((middle, self.h / 2 - self._px(15)), GREETING, fill=255, anchor="mm",
                                   font=pick_font(GREETING, self._px(13), True))
        shade = words.filter(ImageFilter.GaussianBlur(2 * self.scale)).point(lambda a: a // 2)
        return self._to_layer(Image.composite(Image.new("RGBA", words.size, (255, 255, 255, 255)),
                                              Image.merge("RGBA", [Image.new("L", words.size, 0)] * 3 + [shade]), words))

    def _draw_wave(self, inside, wave, now):
        """Draw soft coloured hills, mirrored below, that grow with your voice. They are white where they overlap."""
        while self.heard and self.heard[0][0] <= now:
            loudness = self.heard.popleft()[1]
            wave.loudest = max(wave.loudest * 0.995, loudness)  # so it suits quiet and loud microphones
            wave.goal = (loudness / wave.loudest) ** 0.7 if loudness > wave.loudest * 0.08 else 0
        passed, wave.drawn = min(now - wave.drawn, 0.1), now
        goal = getattr(wave, "goal", 0)
        wave.level += (goal - wave.level) * (1 - math.exp(-(22 if goal > wave.level else 7) * passed))
        wave.turn += passed * (1.2 + 3 * wave.level)

        left, right = self._px(74), inside.shape[1] - self._px(26)
        middle, tall = self.h / 2 + self._px(10), self._px(15)
        top, bottom = round(middle - tall) - 1, round(middle + tall) + 2
        x = np.linspace(-1, 1, right - left, dtype=np.float32)
        away = np.abs(np.arange(top, bottom, dtype=np.float32)[:, None] - middle)
        ends = np.clip(1 - x ** 2, 0, 1) ** 2  # flat at both ends
        light, cover = np.zeros((bottom - top, right - left, 3), np.float32), 0
        for i, colour in enumerate(WAVE):
            hills = 0
            for j in range(3):
                seed = i * 2.1 + j * 1.7
                place = 0.62 * math.sin(wave.turn * (0.31 + 0.07 * j) + seed * 2.3)
                size = 0.55 + 0.45 * math.sin(wave.turn * (1.1 + 0.23 * j) + seed)
                hills = np.maximum(hills, size * np.exp(-((x - place) / (0.17 + 0.04 * j)) ** 2))
            height = hills * ends * tall * (0.12 + 0.88 * wave.level)
            shape = np.clip(height - away + 0.5, 0, 1) * np.clip(height, 0, 1)
            shape *= 0.55 + 0.45 * np.clip(away / np.maximum(height, 1), 0, 1)  # brighter towards the edge
            light += shape[..., None] * colour[::-1]
            cover = np.maximum(cover, shape)
        line = np.clip(1.1 * self.scale - away, 0, 1) * (1 - np.abs(x) ** 3) * 0.75  # the thin line through the middle
        light += line[..., None]
        cover = np.maximum(cover, line)
        overlap = np.clip(light.sum(axis=2, keepdims=True) - 1.7, 0, 1) * 0.6
        light = np.clip(light + overlap, 0, 1)
        spot = inside[top:bottom, left:right]
        spot *= 1 - 0.85 * cover[..., None]
        spot += light * (1 - spot)

    def _prepare_scroll(self, lines, font, left):
        """Draw a long message on a tall strip, and note which line each word is on."""
        line, edge = self._px(LINE), self.h  # an empty screenful above and below
        strip = Image.new("L", (self.w, line * len(lines) + 2 * edge), 0)
        draw, places = ImageDraw.Draw(strip), []
        for row, words in enumerate(lines):
            draw.text((left, edge + (row + 0.5) * line), " ".join(words), font=font, fill=255, anchor="lm")
            places.extend([row] * len(words))
        shade = strip.filter(ImageFilter.GaussianBlur(2 * self.scale))
        reach = np.abs(np.arange(self.h) + 0.5 - self.h / 2) / self.scale
        return SimpleNamespace(
            letters=np.asarray(strip, np.float32) / 255, shade=np.asarray(shade, np.float32) / 510,
            places=places, lines=len(lines), at=0.0, until=0.0, drawn=None, shown=time.perf_counter(),
            fade=np.clip((LINE + 2 - reach) / 3, 0, 1).astype(np.float32)[:, None])

    def _scrolled(self, scroll, now):
        """The part of a long message to show now: the line being spoken, and the next one."""
        times = [scroll.spoken.get(i) for i in range(len(scroll.places))]
        scroll.until = 0.0
        if not scroll.spoken:  # not spoken aloud, so go at reading speed
            times = [scroll.shown + 2 + i / 3 for i in range(len(times))]
            scroll.until = times[-1]
        current = max(sum(at is not None and at <= now for at in times) - 1, 0)
        goal = min(scroll.places[current], scroll.lines - 2)
        passed = min(now - scroll.drawn, 0.1) if scroll.drawn else 0
        scroll.drawn = now
        scroll.at += (goal - scroll.at) * (1 - math.exp(-9 * passed))  # glides to the next line
        top = self.h + (scroll.at + 1) * self._px(LINE) - self.h / 2
        whole, part = int(top), top - int(top)
        cut = lambda strip: strip[whole:whole + self.h] * (1 - part) + strip[whole + 1:whole + 1 + self.h] * part
        letters = cut(scroll.letters) * scroll.fade
        shade = cut(scroll.shade) * scroll.fade
        layer = np.empty((self.h, self.w, 4), np.float32)
        layer[..., :3] = letters[..., None]
        layer[..., 3] = letters + shade * (1 - letters)
        return layer

    def _draw_crack(self, inside, now):
        """The crack spreads from the middle, and stays inside the glass."""
        larger = max(1, round(CRACK_SIZE * self.scale))
        strip = Image.open(CRACK)
        step, width = sum(now - self.cracked >= when for when in CRACK_STEPS) - 1, strip.width // len(CRACK_STEPS)
        picture = strip.crop((step * width, 0, (step + 1) * width, strip.height)).resize((width * larger, strip.height * larger), Image.NEAREST)
        whole = Image.new("RGBA", (inside.shape[1], inside.shape[0]))
        whole.paste(picture, ((whole.width - picture.width) // 2, (whole.height - picture.height) // 2))
        self._blend(inside, self._to_layer(whole))

    def _beat(self, times, now):
        """How fresh the last beat is, from 1 to 0, and which way it jumps."""
        heard = sum(now >= when - 0.02 for when in times) - 1
        return (math.exp(-max(now - times[heard], 0) / 0.11) if heard >= 0 else 0), 1 if heard % 2 else -1

    @staticmethod
    def _popped(layer, zoom, turn=0, right=0, up=0):
        """A picture made bigger around its middle, turned and moved a little."""
        if zoom < 1.004:
            return layer
        height, width = layer.shape[:2]
        cos, sin = math.cos(math.radians(turn)) / zoom, math.sin(math.radians(turn)) / zoom
        x, y = width / 2 + right, height / 2 - up
        moved = (cos, sin, width / 2 - cos * x - sin * y, -sin, cos, height / 2 + sin * x - cos * y)
        return np.dstack([np.asarray(Image.fromarray(layer[..., i]).transform((width, height), Image.AFFINE, moved, Image.BILINEAR)) for i in range(4)])

    def _glitch_power(self, now):
        """How broken the bar is: a burst at each word, more and more towards the end of the song, and settling after it."""
        glitch = self.glitch
        if glitch.left:
            since = now - glitch.left
            return 0.5 if 1.35 < since < 1.45 else 1.5 * max(1 - since / 0.5, 0) ** 1.5  # with one last twitch
        heard = sum(now >= when - 0.04 for when in glitch.times) - 1
        if heard < 0:
            return 0.5
        if glitch.beat:
            so_far = heard / max(len(glitch.times) - 1, 1)
            power = max((0.55 + 0.4 * so_far) * max(1 - (now - glitch.times[heard] + 0.02) / 0.17, 0), 0.05 + 0.12 * so_far)
            return power if so_far < 1 else max(power, 1.5 * min(max((now - glitch.ends + 0.75) / 0.75, 0), 1) ** 1.6)
        burst = 0.95 * max(1 - (now - glitch.times[heard] + 0.04) / 0.2, 0)
        power = max(burst, 0.1 + 0.14 * heard / max(len(glitch.times) - 1, 1))
        if heard == len(glitch.times) - 1:
            power = max(power, 1.5 * min(max((now - glitch.ends + 0.75) / 0.75, 0), 1) ** 1.6)
        return power

    def _break_up(self, canvas, now):
        """Rows jump sideways, blocks get mixed up, and red and blue come apart."""
        power = self._glitch_power(now) * GLITCH * self.glitch.power
        if self.glitch.left and now - self.glitch.left > 1.5:
            self.glitch = None
        if power <= 0.02:
            return
        dice, block = np.random.default_rng(int(now * 15)), max(3, self._px(GLITCH_BLOCK))  # each mess holds for a moment
        height, width = canvas.shape[:2]
        whole, y = canvas.copy(), 0

        def shifted(picture, by):
            moved = np.zeros_like(picture)
            if by > 0:
                moved[:, by:] = picture[:, :-by]
            elif by < 0:
                moved[:, :by] = picture[:, -by:]
            else:
                moved[:] = picture
            return moved

        while y < self.full[1]:
            rows, jump = block * int(dice.integers(1, 4)), round((dice.random() - 0.5) * 12 * power) * block
            if dice.random() < power * 0.5:
                canvas[y:y + rows] = shifted(whole[y:y + rows], jump)
            y += rows

        look = self.look or self.old
        left, top = self.spray[0] + (look.left if look else 0), self.pad
        down, across = self.h // block, max((width - self.pad - left) // block, 1)
        groups, each = dice.random((down // 2 + 1, across // 3 + 1)).repeat(2, 0).repeat(3, 1)[:down, :across], dice.random((down, across))
        for row, column in zip(*np.nonzero((groups < power * 0.13) | (groups > 1 - power * 0.1) | (each < power * 0.035))):
            y, x = top + row * block, left + column * block
            spot = canvas[y:y + block, x:x + block]
            if each[row, column] < power * 0.035:
                spot[:-1, :-1, :3], spot[:-1, :-1, 3] = GLITCH_COLOURS[dice.integers(3)], 1
            elif groups[row, column] < 0.5:  # another piece of the bar
                other_y = min(max(y + int(dice.integers(-3, 4)) * block, 0), height - block)
                other_x = min(max(x + int(dice.integers(-7, 8)) * block, 0), width - block)
                spot[:] = whole[other_y:other_y + block, other_x:other_x + block][:spot.shape[0], :spot.shape[1]]
            else:  # without its detail
                spot[:] = whole[y + block // 2, min(x + block // 2, width - 1)]

        apart = round(power * (4 + dice.random() * 12) * self.scale / 2.9)
        if apart:
            red, blue = shifted(canvas[..., 2:], -apart), shifted(canvas[..., [0, 3]], apart)
            np.maximum(canvas[..., 2], red[..., 0], out=canvas[..., 2])
            np.maximum(canvas[..., 0], blue[..., 0], out=canvas[..., 0])
            np.maximum(canvas[..., 3], np.maximum(red[..., 1], blue[..., 1]), out=canvas[..., 3])
        for number in range(int(power * 16)):  # loose blocks around it
            size = block if number % 4 == 0 else max(2, round(block * 0.6))
            x, y = left - 2 * block + int(dice.integers(across + 4)) * block, int(dice.integers((self.full[1] + self.spray[1] // 2) // block)) * block
            spot = canvas[max(y, 0):y + size, max(x, 0):max(x + size, 0)]
            spot[..., :3], spot[..., 3] = GLITCH_COLOURS[number % 3] * 0.75, 0.75

    def _prepare_words(self, words, times):
        """Draw each word of a song line on its own, and make the bar fit the longest one."""
        left, end = self._px(74), self._px(28)
        font = pick_font(" ".join(words), self._px(23), True)
        room = max(min(max(math.ceil(font.getlength(word)) for word in words), self.w - left - end), self._px(90))
        self.open_width, self.scroll = left + room + end, None
        layers = []
        for word in words:
            letters = Image.new("RGBA", (room + end, self.h), (255, 255, 255, 0))
            ImageDraw.Draw(letters).text((room / 2, self.h / 2), fit(word, font, room), font=font, fill=(255, 255, 255, 255), anchor="mm")
            shade = Image.new("RGBA", letters.size, (0, 0, 0, 0))
            shade.putalpha(letters.getchannel("A").filter(ImageFilter.GaussianBlur(2 * self.scale)).point(lambda a: a // 2))
            layers.append(self._to_layer(Image.alpha_composite(shade, letters)))
        return SimpleNamespace(layers=layers, times=times, left=left, glitch=False, beat=False)

    def _draw_words(self, inside, ticker, now):
        """The word that is heard now scrolls in from below, and pushes the one before it out at the top."""
        heard = sum(now >= when - WORD / 2 for when in ticker.times) - 1
        if heard < 0:
            return
        part = min((now - ticker.times[heard] + WORD / 2) / WORD, 1)
        if ticker.glitch:  # block by block instead
            layer, size = ticker.layers[heard], max(3, self._px(GLITCH_BLOCK))
            if heard and part < 1:
                blocks = np.random.default_rng(heard).random((layer.shape[0] // size + 1, layer.shape[1] // size + 1)) < part
                there = blocks.repeat(size, 0).repeat(size, 1)[:layer.shape[0], :layer.shape[1], None]
                layer = np.where(there, layer, ticker.layers[heard - 1])
            if ticker.beat:
                hit, side = self._beat(ticker.times, now)
                layer = self._popped(ticker.layers[heard], 1 + 0.38 * hit, 6 * side * hit, 7 * side * hit * self.scale, 5 * hit * self.scale)
            target = inside[:, ticker.left:ticker.left + layer.shape[1]]
            self._blend(target, layer[:, :target.shape[1]])
            return
        part = part * part * (3 - 2 * part)
        for number, up, strength in ((heard - 1, part, 1 - part), (heard, part - 1, part)):
            if number < 0 or strength <= 0:
                continue
            layer, shift = ticker.layers[number], round(up * self.h * 0.62)
            target = inside[:, ticker.left:ticker.left + layer.shape[1]]
            layer = layer[:, :target.shape[1]]
            if shift >= 0:
                target, layer = target[:self.h - shift], layer[shift:]
            else:
                target, layer = target[-shift:], layer[:self.h + shift]
            self._blend(target, layer * strength)

    def _write(self, title, subtitle, art):
        """Draw the words with a soft shadow, and work out how far to open for them."""
        words = Image.new("RGBA", (self.w, self.h), (255, 255, 255, 0))
        draw = ImageDraw.Draw(words)
        left, room, middle = self._px(74), self.w - self._px(74 + 28), self.h / 2
        big, small = pick_font(title, self._px(16), True), pick_font(subtitle or title, self._px(13), False)
        self.scroll, lines = None, []
        if subtitle:
            lines = [(fit(title, big, room), big, 255, -10), (fit(subtitle, small, room), small, 215, 11)]
        elif big.getlength(title) <= room:
            lines = [(title, big, 255, 0)]
        else:  # a longer reply, on two lines
            wrapped = wrap(title, small, room)
            if len(wrapped) > 2:
                self.scroll = self._prepare_scroll(wrapped, small, left)
                self.open_width = self.w
            else:
                lines = [(" ".join(line), small, 255, y) for line, y in zip(wrapped, (-9, 9))]
        for text, font, strength, y in lines:
            draw.text((left, middle + self._px(y)), text, font=font, fill=(255, 255, 255, strength), anchor="lm")
        if lines:
            self.open_width = min(self.w, left + round(max(font.getlength(text) for text, font, *_ in lines))
                                  + self._px(28))
        shade = Image.new("RGBA", words.size, (0, 0, 0, 0))
        shade.putalpha(words.getchannel("A").filter(ImageFilter.GaussianBlur(2 * self.scale)).point(lambda a: a // 2))
        self.text = self._to_layer(Image.alpha_composite(shade, words))
        self.icon = None
        if art:
            size = self._px(50)
            circle = Image.new("L", (size * 4, size * 4), 0)
            ImageDraw.Draw(circle).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
            cover = art.resize((size, size), Image.LANCZOS)
            cover.putalpha(circle.resize((size, size), Image.LANCZOS))
            self.icon = self._to_layer(cover)


def wrap(text, font, room):
    """Break text into lines of words. A word that is too long for a line is shortened."""
    lines = [[]]
    for word in text.split():
        if lines[-1] and font.getlength(" ".join(lines[-1] + [word])) > room:
            lines.append([])
        lines[-1].append(fit(word, font, room))
    return lines


def pick_font(text, size, bold):
    """Segoe UI has no Korean, Japanese or Chinese letters, so song names in those need another font."""
    names = ["seguisb.ttf" if bold else "segoeui.ttf"]
    if any("\uac00" <= c <= "\ud7a3" or "\u1100" <= c <= "\u11ff" for c in text):
        names.insert(0, "malgunbd.ttf" if bold else "malgun.ttf")
    elif any("\u3040" <= c <= "\u30ff" for c in text):
        names.insert(0, "YuGothB.ttc" if bold else "YuGothM.ttc")
    elif any("\u3400" <= c <= "\u9fff" for c in text):
        names.insert(0, "msyhbd.ttc" if bold else "msyh.ttc")
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def fit(text, font, room):
    if font.getlength(text) <= room:
        return text
    while text and font.getlength(text + "…") > room:
        text = text[:-1]
    return text.rstrip() + "…"
