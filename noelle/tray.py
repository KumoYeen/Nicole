"""Noelle's icon by the clock, which she runs from instead of a window. Click it for a small menu."""
import ctypes
import threading
from ctypes import wintypes
from pathlib import Path

ICON = Path(__file__).parent / "faces" / "tray.ico"
CLICKED, UPDATE, CLOSE, DESTROY = 0x8001, 0x8002, 0x0010, 0x0002  # window messages
LEFT_UP, RIGHT_UP = 0x0202, 0x0205
QUIT = 1  # menu item; the others are numbered from 10

user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32")
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
Handler = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WindowClass(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("handler", Handler), ("extra1", ctypes.c_int), ("extra2", ctypes.c_int),
                ("instance", wintypes.HINSTANCE), ("icon", wintypes.HICON), ("cursor", wintypes.HANDLE),
                ("brush", wintypes.HBRUSH), ("menu", wintypes.LPCWSTR), ("name", wintypes.LPCWSTR)]


class IconData(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("window", wintypes.HWND), ("id", wintypes.UINT), ("flags", wintypes.UINT),
                ("message", wintypes.UINT), ("icon", wintypes.HICON), ("tip", wintypes.WCHAR * 128),
                ("state", wintypes.DWORD), ("state_mask", wintypes.DWORD), ("info", wintypes.WCHAR * 256),
                ("version", wintypes.UINT), ("title", wintypes.WCHAR * 64), ("info_flags", wintypes.DWORD),
                ("guid", ctypes.c_byte * 16), ("balloon", wintypes.HICON)]


for function, result, arguments in (
    (user32.DefWindowProcW, ctypes.c_ssize_t, [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]),
    (user32.CreateWindowExW, wintypes.HWND, [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
     + [ctypes.c_int] * 4 + [wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]),
    (user32.LoadImageW, wintypes.HANDLE, [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT] + [ctypes.c_int] * 2
     + [wintypes.UINT]),
    (user32.CreatePopupMenu, wintypes.HMENU, []),
    (user32.AppendMenuW, wintypes.BOOL, [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]),
    (user32.TrackPopupMenu, ctypes.c_int, [wintypes.HMENU, wintypes.UINT] + [ctypes.c_int] * 3
     + [wintypes.HWND, wintypes.LPVOID]),
    (user32.DestroyMenu, wintypes.BOOL, [wintypes.HMENU]),
    (user32.SetForegroundWindow, wintypes.BOOL, [wintypes.HWND]),
    (user32.PostMessageW, wintypes.BOOL, [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]),
    (shell32.Shell_NotifyIconW, wintypes.BOOL, [wintypes.DWORD, ctypes.POINTER(IconData)]),
    (kernel32.GetModuleHandleW, wintypes.HMODULE, [wintypes.LPCWSTR]),
    (kernel32.CreateMutexW, wintypes.HANDLE, [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]),
):
    function.restype, function.argtypes = result, arguments


def only_copy():
    """False if she is already running."""
    only_copy.lock = kernel32.CreateMutexW(None, False, "NoelleIsRunning")  # held until the app ends
    return ctypes.get_last_error() != 183


def message(text):
    user32.MessageBoxW(None, text, "Noelle", 0x40 | 0x10000)


class Tray:
    def __init__(self, items, on_quit):
        """Show the icon. items are (words, function) for the menu; on_quit runs when Quit is picked."""
        self.items, self.on_quit = items, on_quit
        self.status, self.window, self.added = "Noelle is starting...", None, False
        self.ready = threading.Event()
        self.update = threading.Event()  # set when she should load changed code
        threading.Thread(target=self._run, daemon=True).start()
        self.ready.wait(5)

    def say(self, status):
        """Change the words shown when the mouse is over the icon."""
        self.status = status
        if self.added:
            self._icon(1)

    def _load_image(self, size):
        return user32.LoadImageW(None, str(ICON), 1, size, size, 0x10)

    def become(self, items, on_quit):
        """Go on with this version of the code, which may be the other one's, with her own icon and menu."""
        self.__class__ = Tray
        self.items, self.on_quit = items, on_quit
        self.image = self._load_image(user32.GetSystemMetrics(49)) or self.image
        self.say(self.status)

    def _icon(self, action):
        data = IconData(size=ctypes.sizeof(IconData), window=self.window, id=1, flags=7, message=CLICKED,
                        icon=self.image, tip=self.status[:127])
        return bool(shell32.Shell_NotifyIconW(action, ctypes.byref(data)))

    def _run(self):
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        self.handler = Handler(self._handle)  # kept, or Python would throw it away while Windows still uses it
        instance = kernel32.GetModuleHandleW(None)
        kind = WindowClass(handler=self.handler, instance=instance, name="NoelleTray")
        user32.RegisterClassW(ctypes.byref(kind))
        self.taskbar_restarted = user32.RegisterWindowMessageW("TaskbarCreated")
        size = user32.GetSystemMetrics(49)
        self.image = self._load_image(size)
        self.window = user32.CreateWindowExW(0, "NoelleTray", "Noelle", 0, 0, 0, 0, 0, None, None, instance, None)
        self.added = self._icon(0)
        self.ready.set()
        note = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(note), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(note))
            user32.DispatchMessageW(ctypes.byref(note))

    def _handle(self, window, kind, first, second):
        if kind == CLICKED and second in (LEFT_UP, RIGHT_UP):
            self._menu()
        elif kind == UPDATE:
            self.update.set()
        elif kind == CLOSE:
            self._quit()
        elif kind == self.taskbar_restarted:
            self.added = self._icon(0)
        else:
            return user32.DefWindowProcW(window, kind, first, second)
        return 0

    def _menu(self):
        menu = user32.CreatePopupMenu()
        user32.AppendMenuW(menu, 1, 0, self.status)  # greyed out
        user32.AppendMenuW(menu, 0x800, 0, None)
        for number, (words, _) in enumerate(self.items, 10):
            user32.AppendMenuW(menu, 0, number, words)
        user32.AppendMenuW(menu, 0x800, 0, None)
        user32.AppendMenuW(menu, 0, QUIT, "Quit Noelle")
        spot = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(spot))
        user32.SetForegroundWindow(self.window)  # otherwise the menu stays open when you click elsewhere
        picked = user32.TrackPopupMenu(menu, 0x100 | 0x80 | 0x20, spot.x, spot.y, 0, self.window, None)
        user32.PostMessageW(self.window, 0, 0, 0)
        user32.DestroyMenu(menu)
        if picked == QUIT:
            self._quit()
        elif picked >= 10:
            try:
                self.items[picked - 10][1]()
            except OSError as error:
                print(f"   Couldn't open that: {error}")

    def _quit(self):
        self._icon(2)
        self.on_quit()
