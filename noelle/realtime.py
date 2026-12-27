"""The real time, from the internet's time servers, so a PC clock that is wrong doesn't matter.

Until they have answered, or without internet, it is the PC's own time. Which time zone it is comes from Windows."""
import socket
import struct
import threading
import time

SERVERS = ["time.cloudflare.com", "time.windows.com", "pool.ntp.org"]
EVERY = 3600     # seconds between checks
RETRY = 300      # after a check that failed
SURPRISING = 60  # when the PC seems to be off by more than this, a second server has to agree
SINCE_1970 = 2208988800  # the servers count from 1900

_lock = threading.Lock()
_off = 0.0       # what to add to the PC's time
_next = 0.0      # when to check again, by the monotonic clock
_gap = None      # between the PC's time and the monotonic clock: it jumps when someone sets the PC's clock


def ask(server):
    """How many seconds the PC's clock is behind, by one server."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as line:
        line.settimeout(3)
        line.connect((server, 123))
        sent = time.time()
        line.send(b"\x23" + bytes(47))
        reply, back = line.recv(512), time.time()
    if len(reply) < 48 or reply[0] & 7 != 4 or not 1 <= reply[1] <= 15 or reply[0] >> 6 == 3:
        raise ValueError(f"{server} doesn't know the time")
    came, left = (whole + part / 2**32 - SINCE_1970 for whole, part in struct.iter_unpack("!2I", reply[32:48]))
    return ((came - sent) + (left - back)) / 2


def check():
    """Ask the servers. Returns whether that worked."""
    global _off, _next, _gap
    answers = []
    for server in SERVERS:
        try:
            answers.append(ask(server))
        except (OSError, ValueError):
            continue
        new = answers[-1]
        if abs(new) < SURPRISING or any(abs(new - other) < 5 for other in answers[:-1]):
            if abs(new - _off) > 2:
                print(f"(The PC's clock is {abs(new):.0f} seconds {'behind' if new > 0 else 'ahead'}. Using the real time.)")
            _off, _gap, _next = new, time.time() - time.monotonic(), time.monotonic() + EVERY
            return True
    _gap, _next = time.time() - time.monotonic(), time.monotonic() + RETRY
    return False


def _check_once():
    try:
        check()
    finally:
        _lock.release()


def now():
    """Like time.time(), but right. It never waits: the servers are asked on the side."""
    jumped = _gap is not None and abs(time.time() - time.monotonic() - _gap) > 2
    if (jumped or time.monotonic() >= _next) and _lock.acquire(blocking=False):
        threading.Thread(target=_check_once, daemon=True).start()
    return time.time() + _off
