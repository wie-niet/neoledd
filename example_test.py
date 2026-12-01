"""
example_test.py: ledclient example.
"""
import time
from neoledd.neoledd_client import LedClient, RemotePixels


if __name__ == "__main__":
    # 30 neoplixes:
    #   0:20  = on_air
    #   20:30 = progressbar
    #
    # Quick test: on_air blinks, progressbar.
    # When disconnected neoledd returns to DEFAULT state.

    with LedClient() as client:
        px = RemotePixels(client, 30)
        for step in range(11):
            on = step % 2 == 0
            px[0:20] = (255, 0, 0) if on else (0, 0, 0)
            frac = step / 10
            px[20:30] = (int(255 * frac), int(255 * (1 - frac)), 0)
            px.show()
            time.sleep(0.5)
