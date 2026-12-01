#!/usr/bin/env python3
"""
neoledd - simple unix file socket pixel-service for neoled strip. Runs as root (for /dev/mem access)


Protocol (binair, Unix stream-socket, max 1 client):
    When connected service sends 1 byte:
        OK          client geaccepteerd
        ERR_CONN    connection refused: already 1 client connected. (connection closed)

    Request message block from client:
        [len][len bytes data]       len is N*3 (R,G,B per pixel)

    Answer byte from neoledd:
        OK          pixels writte to neoledd succesfully
        ERR_WRITE   write to neoledd failed (details in log)
        ERR_COM     comunication error, for example wrong frame length.

States (None = doesn't change anything, last written data stays)
    PIXELS_READY        first state after startup and after client disconnects.
    PIXELS_CONNNECTED   state when client is connected, untill first show().
    PIXELS_SHUTDOWN     state when neoledd stops (systemctl stop)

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

NEOPIXEL_BRIGHTNESS = 0.3


# States: None or list of NEOPIXEL_N colors. 
# Example:
#
#   [(0, 0, 0)] * NEOPIXEL_N                # all off
#   [(40, 0, 0)] * 20 + [(0, 0, 0)] * 10    # first 20 pixels low-red, last 10 pixels off

PIXELS_READY = [(0, 0, 40)] * 20 + [(0, 0, 200),(0, 0, 0),(0, 0, 200),(0, 0, 0),(0, 0, 200)] + [(0, 0, 0)] * 5 # on_air off + 3 blok
PIXELS_CONNECTED = [(0, 0, 0)] * 20 + [(0, 0, 200),(0, 0, 0),(0, 0, 200)] + [(0, 0, 0)] * 7 # on_air off + 2 blok
PIXELS_SHUTDOWN = [(0, 0, 0)] * 20 + [(0, 0, 200)] + [(0, 0, 0)] * 9 #  on_air off + 1 blok


# COM settings
FRAME_BYTES = NEOPIXEL_N * 3
# Statuscodes (same as neoledd_client.py)
OK = 0x00
ERR_WRITE = 0x01
ERR_COM = 0x02
ERR_CONN = 0x03

log = logging.getLogger("neoledd")

def check_pixels(name, colors):
    if colors is not None and len(colors) != NEOPIXEL_N:
        raise ValueError(f"{name} should be None or {NEOPIXEL_N} colors.")


class Strip:
    def __init__(self):
        self.pixels = neopixel.NeoPixel(
            NEOPIXEL_PIN, NEOPIXEL_N, brightness=NEOPIXEL_BRIGHTNESS, auto_write=False
        )
        log.info("initialized '%s' NeoPixel(s) on pin '%s'", NEOPIXEL_N, NEOPIXEL_PIN)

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
            log.warning("connection refused, 1 client is already connected (max 1)")
            try:
                conn.sendall(bytes([ERR_CONN]))
            except OSError:
                pass
            conn.close()
            return
        conn.settimeout(2)                # no answer -> drops client
        self.strip.write_or_none(PIXELS_CONNECTED)
        try:
            conn.sendall(bytes([OK]))     # OK, ready for normal opperation
        except OSError:
            conn.close()
            self.strip.write_or_none(PIXELS_READY)
            return
        self.client = conn
        self.buf.clear()
        log.info("client connected")

    def drop(self):
        try:
            self.client.close()
        except OSError:
            pass
        self.client = None
        self.buf.clear()
        log.info("client disconnected")
        self.strip.write_or_none(PIXELS_READY)

    def on_data(self):
        try:
            chunk = self.client.recv(4096)
        except OSError:
            chunk = b""
        if not chunk:                     # EOF: closed or crashed
            self.drop()
            return
        self.buf += chunk
        while self.buf:
            length = self.buf[0]
            if len(self.buf) < 1 + length:
                break                     # message not complete, keep reading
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
            log.warning("ERR_COM: recieved %d bytes, expected %d.", len(payload), FRAME_BYTES)
            return ERR_COM
        colors = [tuple(payload[i:i + 3]) for i in range(0, FRAME_BYTES, 3)]
        try:
            self.strip.write(colors)
        except Exception as e:
            log.exception("write to neoled failed. (%s)", e)
            return ERR_WRITE
        return OK


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    for name in ("PIXELS_READY", "PIXELS_CONNECTED", "PIXELS_SHUTDOWN"):
        check_pixels(name, globals()[name])

    strip = Strip()
    strip.write_or_none(PIXELS_READY)

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))   # SIGINT, KeyboardInterrupt

    if os.path.exists(SOCK):
        os.unlink(SOCK)
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(SOCK)
    shutil.chown(SOCK, group=GROUP)
    os.chmod(SOCK, 0o660)
    srv.listen()
    log.info("ready on '%s'", SOCK)

    try:
        Server(srv, strip).run()
    except KeyboardInterrupt:
        pass
    finally:
        log.info("exiting...")
        strip.write_or_none(PIXELS_SHUTDOWN)
        srv.close()
        if os.path.exists(SOCK):
            os.unlink(SOCK)


if __name__ == "__main__":
    main()
