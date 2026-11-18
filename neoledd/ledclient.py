"""
ledclient - client voor neoledd. Draait gewoon als user (lid van de groep 'led').

Gebruik:
    from ledclient import LedClient, RemotePixels

    with LedClient() as client:
        pixels = RemotePixels(client, 30)
        pixels[0:20] = (255, 0, 0)       # on_air aan
        pixels[20] = (0, 255, 0)
        pixels.show()                    # één bericht, wacht op de statusbyte

Geef `pixels` aan je bestaande OnAir/Progress-class in plaats van een echte
neopixel.NeoPixel. Zolang die class pixels[i] = (r, g, b), fill() en show()
gebruikt, merkt hij het verschil niet.

Fouten:
    LedError(code)     neoledd meldde een fout (e.code is ERR_WRITE/ERR_COM/ERR_CONN)
    ConnectionError    neoledd is weg
    FileNotFoundError / PermissionError bij het verbinden: service draait niet
                       of je zit niet in de groep 'led'

Sluit je programma af (netjes of via een crash), dan zet neoledd de strip in
de DEFAULT state.
"""
import socket
import threading

SOCK = "/run/neoledd.sock"

# Statuscodes (moeten overeenkomen met neoledd.py)
OK = 0x00
ERR_WRITE = 0x01
ERR_COM = 0x02
ERR_CONN = 0x03

_ERRORS = {
    ERR_WRITE: "schrijven naar de strip mislukt",
    ERR_COM: "communicatiefout (bijv. verkeerde framegrootte)",
    ERR_CONN: "verbinding geweigerd, er is al een client verbonden",
}


class LedError(RuntimeError):
    def __init__(self, code):
        super().__init__(f"neoledd: {_ERRORS.get(code, 'onbekende fout')} (code {code})")
        self.code = code


def _check(status):
    if not status:
        raise ConnectionError("verbinding met neoledd verbroken")
    if status[0] != OK:
        raise LedError(status[0])


class LedClient:
    def __init__(self, path=SOCK):
        self._lock = threading.Lock()
        self._s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self._s.connect(path)
            _check(self._s.recv(1))       # handshake: OK of ERR_CONN
        except BaseException:
            self._s.close()
            raise

    def frame(self, colors):
        data = bytes(max(0, min(255, int(v))) for c in colors for v in c)
        msg = bytes([len(data)]) + data   # ValueError als data > 255 bytes
        with self._lock:                  # request en antwoord blijven bij elkaar
            self._s.sendall(msg)
            status = self._s.recv(1)
        _check(status)

    def close(self):
        self._s.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class RemotePixels:
    """Drop-in voor neopixel.NeoPixel (auto_write=False) met remote show()."""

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

if __name__ == "__main__":
    # Snelle test: on_air knippert, progressbar loopt van groen naar rood.
    # Stop het script daarna eens met kill -9: de strip moet naar DEFAULT gaan.
    import time

    with LedClient() as client:
        px = RemotePixels(client, 30)
        for step in range(11):
            on = step % 2 == 0
            px[0:20] = (255, 0, 0) if on else (0, 0, 0)
            frac = step / 10
            px[20:30] = (int(255 * frac), int(255 * (1 - frac)), 0)
            px.show()
            time.sleep(0.5)
