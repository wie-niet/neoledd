#!/usr/bin/env python3
"""
neoledd - dom pixel-service voor de 30-leds strip. Draait als root.

Protocol (binair, over een Unix stream-socket, maximaal 1 client):
    Bij het verbinden stuurt de service 1 byte terug:
        OK        client geaccepteerd
        ERR_CONN  geweigerd: er is al een client verbonden (verbinding wordt gesloten)
    Daarna per bericht van de client:
        [len][len bytes data]       len moet N*3 = 90 zijn (R,G,B per pixel)
    Antwoord per bericht: 1 byte
        OK         frame op de strip gezet
        ERR_WRITE  schrijven naar de strip mislukt (details in de log)
        ERR_COM    communicatiefout, bijv. len != 90 (het bericht wordt genegeerd)

States (None = strip met rust laten, anders een lijst van NEOPIXEL_N (r, g, b)):
    PIXELS_READY      bij het opstarten en nadat de client weg is
                       (netjes gesloten, crash of kill -9)
    PIXELS_CONNECTED  zodra een client verbindt
    PIXELS_SHUTDOWN   als neoledd zelf stopt (systemctl stop, Ctrl-C, crash)

Installatie (eenmalig):
    install.sh
Remove:
    sudo systemctl disable --now neoledd
    sudo rm /etc/systemd/system/neoledd.service /opt/neoledd/neoledd.py
    sudo rm -rf /opt/neoledd/
    sudo systemctl daemon-reload

Logs: journalctl -u neoledd
"""
import logging
import os
import select
import shutil
import signal
import socket
import sys

import board
import neopixel

# socket path:
SOCK = "/run/neoledd.sock"

GROUP = "neoledd"

# Neopixel size:
NEOPIXEL_PIN = board.D13
NEOPIXEL_N = 30

NEOPIXEL_BRIGHTNESS = 0.3             # harde begrenzing, ongeacht wat de client stuurt


# States: None of een lijst van NEOPIXEL_N kleuren. Voorbeelden:
#   [(0, 0, 0)] * NEOPIXEL_N                          alles uit
#   [(40, 0, 0)] * 20 + [(0, 0, 0)] * 10     on_air-zone zwak rood, progressbar uit

PIXELS_READY = [(0, 0, 40)] * 20 + [(0, 0, 200),(0, 0, 0),(0, 0, 200),(0, 0, 0),(0, 0, 200)] + [(0, 0, 0)] * 5 # on_air off + 3 blok
PIXELS_CONNECTED = [(0, 0, 0)] * 20 + [(0, 0, 200),(0, 0, 0),(0, 0, 200)] + [(0, 0, 0)] * 7 # on_air off + 2 blok
PIXELS_SHUTDOWN = [(0, 0, 0)] * 20 + [(0, 0, 200)] + [(0, 0, 0)] * 9 #  on_air off + 1 blok


# COM settings
FRAME_BYTES = NEOPIXEL_N * 3
# Statuscodes (moeten overeenkomen met ledclient.py)
OK = 0x00
ERR_WRITE = 0x01
ERR_COM = 0x02
ERR_CONN = 0x03

log = logging.getLogger("neoledd")

def check_pixels(name, colors):
    if colors is not None and len(colors) != NEOPIXEL_N:
        raise ValueError(f"{name} moet None zijn of {NEOPIXEL_N} kleuren bevatten")


class Strip:
    def __init__(self):
        self.pixels = neopixel.NeoPixel(
            NEOPIXEL_PIN, NEOPIXEL_N, brightness=NEOPIXEL_BRIGHTNESS, auto_write=False
        )
        log.info("initialized %s NeoPixel(s) on '%s'", NEOPIXEL_N, NEOPIXEL_PIN)

    def write(self, colors):
        log.debug("pixels.show(%s)", [f"{r:02x}{g:02x}{b:02x}" for (r,g,b) in colors])
        for i, c in enumerate(colors):
            self.pixels[i] = c
        self.pixels.show()

    def write_or_none(self, colors):
        """write colors or ignore if colors is None."""
        if colors is not None:
            try:
                self.write(colors)
            except Exception:
                log.exception("write pixels failed!", exc_info=True)


class Server:
    """Single-threaded: select() bewaakt de listen-socket en de ene client."""

    def __init__(self, srv, strip):
        self.srv = srv
        self.strip = strip
        self.client = None
        self.buf = bytearray()

    def run(self):
        while True:
            socks = [self.srv] + ([self.client] if self.client else [])
            readable, _, _ = select.select(socks, [], [])
            for s in readable:
                if s is self.srv:
                    self.on_accept()
                elif s is self.client:    # kan in deze ronde al gedropt zijn
                    self.on_data()

    def on_accept(self):
        conn, _ = self.srv.accept()
        if self.client is not None:
            log.warning("verbinding geweigerd: er is al een client verbonden (max 1)")
            try:
                conn.sendall(bytes([ERR_CONN]))
            except OSError:
                pass
            conn.close()
            return
        conn.settimeout(2)                # een client die antwoorden niet leest, wordt gedropt
        self.strip.write_or_none(PIXELS_CONNECTED)
        try:
            conn.sendall(bytes([OK]))     # pas nu mag de client verder
        except OSError:
            conn.close()
            self.strip.write_or_none(PIXELS_READY)
            return
        self.client = conn
        self.buf.clear()
        log.info("client verbonden")

    def drop(self):
        try:
            self.client.close()
        except OSError:
            pass
        self.client = None
        self.buf.clear()
        log.info("client losgekoppeld")
        self.strip.write_or_none(PIXELS_READY)

    def on_data(self):
        try:
            chunk = self.client.recv(4096)
        except OSError:
            chunk = b""
        if not chunk:                     # EOF: netjes gesloten of gecrasht
            self.drop()
            return
        self.buf += chunk
        while self.buf:
            length = self.buf[0]
            if len(self.buf) < 1 + length:
                break                     # bericht nog niet compleet
            payload = bytes(self.buf[1:1 + length])
            del self.buf[:1 + length]
            status = self.process(payload)
            try:
                self.client.sendall(bytes([status]))
            except OSError:
                self.drop()
                return

    def process(self, payload):
        if len(payload) != FRAME_BYTES:
            log.warning("ERR_COM: bericht van %d bytes, verwacht %d", len(payload), FRAME_BYTES)
            return ERR_COM
        colors = [tuple(payload[i:i + 3]) for i in range(0, FRAME_BYTES, 3)]
        try:
            self.strip.write(colors)
        except Exception:                 # bijv. hardwarefout
            log.exception("frame schrijven mislukt")
            return ERR_WRITE
        return OK


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    for name in ("PIXELS_READY", "PIXELS_CONNECTED", "PIXELS_SHUTDOWN"):
        check_pixels(name, globals()[name])

    strip = Strip()
    strip.write_or_none(PIXELS_READY)

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))   # SIGINT geeft KeyboardInterrupt

    if os.path.exists(SOCK):
        os.unlink(SOCK)
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(SOCK)
    shutil.chown(SOCK, group=GROUP)
    os.chmod(SOCK, 0o660)
    srv.listen()
    log.info("klaar op %s", SOCK)

    try:
        Server(srv, strip).run()
    except KeyboardInterrupt:
        pass
    finally:
        log.info("afsluiten")
        strip.write_or_none(PIXELS_SHUTDOWN)
        srv.close()
        if os.path.exists(SOCK):
            os.unlink(SOCK)


if __name__ == "__main__":
    main()
