"""Looks at the screen behind the bar, without the bar itself. So the glass stays live, and Nicole still shows up in screenshots and
when you share your screen. The Windows Magnifier's own tools can leave windows out of what they see."""
import ctypes
from ctypes import wintypes

import numpy as np

H, I, U = ctypes.c_void_p, ctypes.c_int, wintypes.UINT
MARK = "GlassBar"  # what every bar is marked with; during a swap there are two

user32 = ctypes.WinDLL("user32")


class Header(ctypes.Structure):
    _fields_ = [("width", U), ("height", U), ("format", ctypes.c_byte * 16), ("stride", U), ("offset", U), ("size", ctypes.c_size_t)]


Scaled = ctypes.WINFUNCTYPE(wintypes.BOOL, H, H, Header, H, Header, wintypes.RECT, wintypes.RECT, H)

for function, result, arguments in (
        (user32.CreateWindowExW, H, [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD] + [I] * 4 + [H] * 4),
        (user32.SetLayeredWindowAttributes, wintypes.BOOL, [H, wintypes.DWORD, ctypes.c_ubyte, wintypes.DWORD]),
        (user32.IsWindowVisible, wintypes.BOOL, [H]),
        (user32.DestroyWindow, wintypes.BOOL, [H]),
        (user32.FindWindowExW, H, [H, H, wintypes.LPCWSTR, wintypes.LPCWSTR]),
        (user32.SetPropW, wintypes.BOOL, [H, wintypes.LPCWSTR, H]),
        (user32.GetPropW, H, [H, wintypes.LPCWSTR])):
    function.restype, function.argtypes = result, arguments


def bars():
    found, window = [], None
    while window := user32.FindWindowExW(None, window, "Static", None):
        if user32.GetPropW(window, MARK):
            found.append(window)
    return found


class Behind:
    """Use it only on the thread that made it. Windows allows one at a time."""

    def __init__(self, bar, width, height):
        """Raises OSError if this PC can't do it."""
        user32.SetPropW(bar, MARK, 1)
        self.width, self.height, self.picture, self.host, self.left_out = width, height, None, None, None
        self.tools = ctypes.WinDLL("magnification")
        self.tools.MagSetWindowFilterList.argtypes = [H, wintypes.DWORD, I, ctypes.POINTER(H)]
        self.tools.MagSetWindowSource.argtypes = [H, wintypes.RECT]
        self.tools.MagSetImageScalingCallback.argtypes = [H, Scaled]
        if not self.tools.MagInitialize():
            raise OSError("the magnifier didn't start")
        # Never shown; the magnifier just needs a window to work in.
        self.host = user32.CreateWindowExW(0x80000 | 0x20 | 0x08000000 | 0x80, "Static", "", 0x80000000, 0, 0, width, height, None, None, None, None)
        user32.SetLayeredWindowAttributes(self.host, 0, 255, 2)
        self.view = user32.CreateWindowExW(0, "Magnifier", "", 0x50000000, 0, 0, width, height, self.host, None, None, None)
        self.callback = Scaled(self._keep)  # kept, or Python would throw it away while Windows still uses it
        if not self.view or not self.tools.MagSetImageScalingCallback(self.view, self.callback):
            self.close()  # another bar may still have it
            raise OSError("the magnifier can't be used")

    def _keep(self, window, pixels, header, *_):
        if header.width >= self.width and header.height >= self.height and header.stride >= header.width * 4:
            data = np.ctypeslib.as_array(ctypes.cast(pixels + header.offset, ctypes.POINTER(ctypes.c_uint8)), (header.height * header.stride,))
            self.picture = data.reshape(header.height, header.stride)[:self.height, :self.width * 4].reshape(self.height, self.width, 4).copy()
        return 1

    def look(self, x, y):
        """The screen at that place as (height, width, BGRA), or None."""
        self.picture, leave_out = None, [bar for bar in bars() if user32.IsWindowVisible(bar)]  # hidden windows can't be left out yet
        if leave_out != self.left_out:
            self.tools.MagSetWindowFilterList(self.view, 0, len(leave_out), (H * len(leave_out))(*leave_out))
            self.left_out = leave_out
        self.tools.MagSetWindowSource(self.view, wintypes.RECT(x, y, x + self.width, y + self.height))
        return self.picture

    def close(self):
        if self.host:
            user32.DestroyWindow(self.host)
            self.host = None
            self.tools.MagUninitialize()
