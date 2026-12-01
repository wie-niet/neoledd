"""
neoledclient - client for neoledd. 
Runs as normal user (in group 'neoledd').

Usage:
    from neoledclient import LedClient, RemotePixels

    with LedClient() as client:
        pixels = RemotePixels(client, 30)
        pixels[0:20] = (255, 0, 0)       # on_air 'on'
        pixels[20] = (0, 255, 0)
        pixels.show()                    # 1 message, wait for statusbyte

Assign pixels as drop in replacement for neopixel.NeoPixel, as long it only uses the class as:
- pixels[i] = (r, g, b)
- pixels.fill() 
- pixels.show()

Errors/Exceptions:
    LedError(code)     neoledd (deamon reported an error) (e.code is ERR_WRITE/ERR_COM/ERR_CONN)
    ConnectionError    neoledd communication is gone.
    FileNotFoundError / PermissionError while connecting: service not in group 'neoled'


In the 'neoledd' deamon you can configure DEFAULT states for how neopixel will lightup when not 
connected, connected with no settings, disconnected.
"""
import socket
import threading

SOCK = "/run/neoledd.sock"

# Statuscodes (same as in neoledd.py)
OK = 0x00
ERR_WRITE = 0x01
ERR_COM = 0x02
ERR_CONN = 0x03

_ERRORS = {
    ERR_WRITE: "Failed to write to neoled hardware",
    ERR_COM: "Comunication error (wrong framesize)",
    ERR_CONN: "Connection refused, already 1 client connected.",
}


class LedError(RuntimeError):
    def __init__(self, code):
        super().__init__(f"neoledd: {_ERRORS.get(code, 'Unknown Error')} (code {code})")
        self.code = code


def _check(status):
    if not status:
        raise ConnectionError("Lost connection with neoledd.")
    if status[0] != OK:
        raise LedError(status[0])


class LedClient:
    def __init__(self, path=SOCK):
        self._path = path
        self._lock = threading.Lock()
        self.connect()

    def connect(self):
        if hasattr(self, '_s'):
            self._s.close()

        self._s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self._s.connect(self._path)
            _check(self._s.recv(1))       # handshake: OK of ERR_CONN
        except BaseException:
            self._s.close()
            raise

    def _frame(self, colors):
        data = bytes(max(0, min(255, int(v))) for c in colors for v in c)
        msg = bytes([len(data)]) + data   # ValueError if data > 255 bytes
        with self._lock:                  # bind request and answer
            self._s.sendall(msg)
            status = self._s.recv(1)
        _check(status)

    def frame(self, colors, retries=1):
        try:
            self._frame(colors)
        except (BrokenPipeError, OSError) as e:
            #  retry to connect.
            if retries >= 0:
                try:
                    self.connect()
                except Exception as e:
                    if retries == 0:
                        raise Exception("last retry but got exception during re-connect.") from e

                self.frame(colors, retries=retries-1)
            else:
                raise Exception("max retries exceeded") from e

    def close(self):
        self._s.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class RemotePixels:
    """Drop-in for neopixel.NeoPixel (auto_write=False) with remote show()."""

    def __init__(self, client, n=30):
        self.client = client
        self.buf = [(0, 0, 0)] * n
        self._lock = threading.Lock()     # blink-thread en hoofdthread delen de buffer

    def __len__(self):
        return len(self.buf)

    def __getitem__(self, i):
        return self.buf[i]

    def __setitem__(self, i, color):
        with self._lock:
            if isinstance(i, slice):
                idx = range(*i.indices(len(self.buf)))
                if len(color) == 3 and isinstance(color[0], int):
                    colors = [color] * len(idx)       # één kleur voor de hele slice
                else:
                    colors = list(color)              # lijst van kleuren
                for j, c in zip(idx, colors):
                    self.buf[j] = tuple(c)
            else:
                self.buf[i] = tuple(color)

    def fill(self, color):
        with self._lock:
            self.buf = [tuple(color)] * len(self.buf)

    def show(self):
        with self._lock:
            snapshot = list(self.buf)
        self.client.frame(snapshot)

def remote_neopixel(socket_path, pixel_size):
    """Connect to neoledd server over  'socket_path' 
    and return a drop in replacement for neopixel.NeoPixel with size 'pixel_size'."""
    return RemotePixels(LedClient(socket_path), pixel_size)

