"""Plays a video under the bar, in time with a song. In "Song lines.txt" it is a line like this:

    song | 0:00 | video: something.mp4

The video comes from the folder "videos". It has no sound of its own, because the song is already playing."""
import ctypes
import functools
import threading
import time
from ctypes import wintypes
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from overlay import BLOCK, GREENS, HEIGHT, MARGIN, H, Bitmap, user32

FOLDER = Path(__file__).parent / "videos"
WIDTH = 560                  # on a 100% scaled screen; 420 is as wide as the bar
ROUND, FRAME, GAP = 20, 4, 8  # how round, how wide the glass edge is, and the space below the bar
APPEAR, VANISH = 0.6, 0.7    # seconds
SHADOW = 18


@functools.lru_cache(20)
def length(file):
    """How many seconds a video in the folder lasts, or 0 if it can't be played."""
    try:
        import av
        with av.open(str(FOLDER / file)) as video:
            return video.duration / 1e6
    except (ImportError, OSError, TypeError) as error:
        print(f"   Can't play the video {file}: {error}")
        return 0


class SongVideo:
    def __init__(self, overlay):
        self.overlay = overlay
        self.wanted = None  # (file, when it began, where it is paused or None)
        self.closed, self.thread, self.wake = False, None, threading.Event()

    def play(self, file, began):
        """Show this video, which began at this time (as in time.perf_counter). Call it again whenever the time is known better."""
        self.wanted = file, began, None
        self.wake.set()
        if not self.thread:
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()

    def pause(self):
        if self.wanted and self.wanted[2] is None:
            file, began, _ = self.wanted
            self.wanted = file, began, time.perf_counter() - began

    def stop(self):
        self.wanted = None

    def close(self):
        self.wanted, self.closed = None, True
        self.wake.set()

    # ---- everything below runs on the window's own thread ----

    def _run(self):
        try:
            self._prepare()
            while not self.closed:
                if self.wanted:
                    self._show(self.wanted[0])
                else:
                    self.wake.clear()
                    if not self.wanted and not self.closed:
                        self.wake.wait()
        except Exception as error:  # a video is never worth stopping for
            print(f"   Couldn't show the video: {type(error).__name__}: {error}")

    def _prepare(self):
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        self.scale = user32.GetDpiForSystem() / 96
        self.pad, self.frame, self.block = self._px(SHADOW), self._px(FRAME), max(3, self._px(BLOCK))
        self.w, self.h = self._px(WIDTH), round(self._px(WIDTH) * 9 / 16)
        self.size = self.w + 2 * self.pad, self.h + 2 * self.pad
        area = wintypes.RECT()
        user32.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0)  # screen without the taskbar
        self.x = area.right - self._px(MARGIN) - self.w - self.pad
        self.top = area.top + self._px(MARGIN) - self.pad
        self.screen, self.output = user32.GetDC(None), Bitmap(*self.size)

        # The glass edge and the shadow, which stay the same
        mask = self._rounded(self.size, (self.pad, self.pad, self.pad + self.w, self.pad + self.h), self._px(ROUND))
        shadow = mask.filter(ImageFilter.GaussianBlur(self.pad / 3)).transform(self.size, Image.AFFINE, (1, 0, 0, 0, 1, -self._px(3)))
        inner = self._rounded((self.w - 2 * self.frame, self.h - 2 * self.frame), (0, 0, self.w - 2 * self.frame, self.h - 2 * self.frame), self._px(ROUND - FRAME))
        rim = Image.new("L", self.size, 0)
        edge = max(1, round(1.3 * self.scale))
        rim.paste(150, mask=mask)
        rim.paste(26, mask=self._rounded(self.size, (self.pad + edge, self.pad + edge, self.pad + self.w - edge, self.pad + self.h - edge), self._px(ROUND) - edge))
        cover, light = (np.asarray(p, np.float32)[..., None] / 255 for p in (mask, rim))
        colour = np.array((40, 30, 38), np.float32) / 255
        glass = (colour + (1 - colour) * light) * cover
        alpha = cover * 0.95 + (1 - cover) * np.asarray(shadow, np.float32)[..., None] / 255 * 0.34
        self.glass = Image.fromarray((np.concatenate([glass * 0.95, alpha], axis=2) * 255).astype(np.uint8), "RGBA")
        self.inner = inner
        shine = np.clip(1 - np.arange(inner.height) / (inner.height * 0.3), 0, 1) * 0.14 * 255
        self.shine = Image.fromarray(np.repeat(shine.astype(np.uint8)[:, None], inner.width, axis=1), "L")
        self.white = Image.new("RGBA", inner.size, (255,) * 4)

        # When each block comes and goes
        rows, columns = np.arange(self.size[1]) // self.block, np.arange(self.size[0]) // self.block
        dice = np.random.default_rng(4).random((2, rows[-1] + 1, columns[-1] + 1)).astype(np.float32)
        self.order = np.linspace(0, 0.72, rows[-1] + 1, dtype=np.float32)[:, None] + dice[0] * 0.28
        self.order_away = 0.72 - np.linspace(0, 0.72, rows[-1] + 1, dtype=np.float32)[:, None] + dice[0] * 0.28
        green = np.ones((*dice[1].shape, 4), np.float32)
        green[..., :3] = GREENS[np.digitize(dice[1], (0.4, 0.8))]
        self.pixels_of = lambda blocks: blocks.take(rows, axis=0).take(columns, axis=1)
        self.green = (self.pixels_of(green) * 255).astype(np.uint8)
        self.inside = np.asarray(mask) > 100
        self.inside &= (np.arange(self.size[1]) % self.block > 0)[:, None] & (np.arange(self.size[0]) % self.block > 0)

    def _px(self, n):
        return round(n * self.scale)

    @staticmethod
    def _rounded(size, box, radius):
        """A mask with a smooth rounded rectangle."""
        big = Image.new("L", (size[0] * 3, size[1] * 3), 0)
        ImageDraw.Draw(big).rounded_rectangle([box[0] * 3, box[1] * 3, box[2] * 3 - 1, box[3] * 3 - 1], radius * 3, fill=255)
        return big.resize(size, Image.LANCZOS)

    def _show(self, file):
        """Show one video, until it is no longer wanted."""
        import av
        now = time.perf_counter()
        opened, leaving, began, moved = now, None, self.wanted[1], now
        under = 1.0 if self.overlay.look else 0.0  # 1 is below the bar, 0 is in its place
        # Transparent, clicks pass through, never takes the keyboard, on top, not in the taskbar or Alt+Tab.
        window = user32.CreateWindowExW(0x80000 | 0x20 | 0x08000000 | 0x8 | 0x80, "Static", "Nicole's video", 0x80000000,
                                        self.x, self.top, *self.size, None, None, None, None)
        note, shown, picture, last = wintypes.MSG(), False, None, None
        try:
            with av.open(str(FOLDER / file)) as video:
                stream = video.streams.video[0]
                stream.thread_type = "AUTO"
                frames, coming = video.decode(stream), None
                while True:
                    now, wanted = time.perf_counter(), self.wanted
                    if self.closed:
                        return
                    if wanted and wanted[0] == file:
                        # Small corrections go unnoticed, bigger ones mean that you jumped
                        began = began + (wanted[1] - began) * 0.1 if abs(wanted[1] - began) < 0.3 else wanted[1]
                        if leaving and now - leaving > 0.1:  # it's wanted again
                            opened, leaving = now, None
                        at = now - began if wanted[2] is None else wanted[2]
                    else:
                        leaving, at = leaving or now, now - began
                        if now - leaving > VANISH:
                            return

                    # Go to the picture for this moment
                    if coming and not -0.5 < at - coming.time < 1.5 or last is not None and at < last - 0.5:
                        video.seek(int(max(at, 0) / stream.time_base), stream=stream)
                        frames, coming, last = video.decode(stream), None, None
                    fresh = None
                    while True:
                        coming = coming or next(frames, None)
                        if not coming or coming.time > at and (picture is not None or fresh):
                            break
                        fresh, last, coming = coming, coming.time, None
                    if fresh:
                        picture = self._framed(fresh)

                    target = 1.0 if self.overlay.look else 0.0
                    step = (now - moved) / 0.45
                    under, moved = min(max(target, under - step), under + step), now
                    changing = now - opened < APPEAR or leaving
                    if picture is not None and (fresh or changing or under not in (0.0, 1.0) or not shown):
                        self._put(window, picture, (now - opened) / APPEAR, (now - leaving) / VANISH if leaving else 0, under * under * (3 - 2 * under))
                    if picture is not None and not shown:
                        shown = True
                        user32.SetWindowPos(window, H(-1), 0, 0, 0, 0, 0x1 | 0x2 | 0x10 | 0x40)
                    while user32.PeekMessageW(ctypes.byref(note), None, 0, 0, 1):
                        user32.DispatchMessageW(ctypes.byref(note))
                    time.sleep(0.01)
        finally:
            user32.DestroyWindow(window)

    def _framed(self, frame):
        """A picture of the video in its glass frame."""
        width, height = self.inner.size
        inside = Image.fromarray(frame.reformat(width, height, "bgra").to_ndarray(), "RGBA")
        inside = Image.composite(self.white, inside, self.shine)
        whole = self.glass.copy()
        whole.paste(inside, (self.pad + self.frame, self.pad + self.frame), self.inner)
        return np.asarray(whole)

    def _put(self, window, picture, coming, going, under):
        """Put it on the screen, partly in blocks while it appears or leaves."""
        if coming < 1 or going:
            age = self.pixels_of((going if going else coming) * 1.18 - (self.order_away if going else self.order))
            here, fresh = (age < 0, age > -0.14) if going else (age > 0, age < 0.16)
            picture = np.where(here[..., None], picture, 0).astype(np.uint8)
            np.copyto(picture, self.green, where=(here & fresh & self.inside)[..., None])
        self.output.pixels[:] = picture
        size, origin = (ctypes.c_long * 2)(*self.size), (ctypes.c_long * 2)(0, 0)
        place = (ctypes.c_long * 2)(self.x, self.top + round(under * self._px(HEIGHT + GAP)))
        blend = (ctypes.c_ubyte * 4)(0, 0, 255, 1)
        user32.UpdateLayeredWindow(window, None, place, size, self.output.dc, origin, 0, blend, 2)
