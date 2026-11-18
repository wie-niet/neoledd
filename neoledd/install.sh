    sudo mkdir -p /opt/neoledd
    sudo poetry init --directory=/opt/neoledd/ --no-interaction
    sudo poetry add rpi-ws281x adafruit-circuitpython-neopixel --directory=/opt/neoledd/ --no-interaction
    sudo cp neoledd.py /opt/neoledd/neoledd.py
    sudo chown root:root /opt/neoledd/neoledd.py && sudo chmod 755 /opt/neoledd/neoledd.py
    sudo groupadd neoledd
    sudo usermod -aG neoledd $USER            # daarna opnieuw inloggen
    sudo cp neoledd.service /etc/systemd/system/
    sudo systemctl daemon-reload
    sudo systemctl enable --now neoledd
