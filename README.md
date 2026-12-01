
# Neoledd
Simple unix file socket pixel-service for neoled strip. Runs as root (for /dev/mem access)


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


## Installation:
will install into '/opt/neoledd/'.

    ./install.sh

## Usage:
    # use systemctl:
    systemctl start neoledd
    systemctl stop neoledd
    systemctl restart neoledd

    # Logs: 
    journalctl -u neoledd


## Remove:
    sudo systemctl disable --now neoledd
    sudo rm /etc/systemd/system/neoledd.service /opt/neoledd/neoledd.py
    sudo rm -rf /opt/neoledd/
    sudo systemctl daemon-reload

