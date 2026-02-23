import board
import rgbmatrix
import framebufferio
import adafruit_ntp
import rtc
import displayio
import time
import random
import json

from dashboard import Dashboard
from ttc_client import TTCClient
from weather_client import WeatherClient

import terminalio
from adafruit_display_text import label
from adafruit_display_text import bitmap_label

from os import getenv
import ipaddress
import wifi
import socketpool

import ssl
import adafruit_requests
import adafruit_connection_manager

# Get WiFi details, ensure these are setup in settings.toml
ssid = getenv("CIRCUITPY_WIFI_SSID")
password = getenv("CIRCUITPY_WIFI_PASSWORD")

if None in [ssid, password]:
    raise RuntimeError(
        "WiFi settings are kept in settings.toml, "
        "please add them there. The settings file must contain "
        "'CIRCUITPY_WIFI_SSID', 'CIRCUITPY_WIFI_PASSWORD', "
        "at a minimum."
    )

print("got ssid and password", ssid, password)
print("Connecting to WiFi")

#  connect to your SSID
try:
    wifi.radio.connect(ssid, password)
except TypeError:
    print("Could not find WiFi info. Check your settings.toml file!")
    raise

print("Connected to WiFi")



pool = socketpool.SocketPool(wifi.radio)
ntp = adafruit_ntp.NTP(pool, tz_offset=-5)  # EST is -5
rtc.RTC().datetime = ntp.datetime
print("Time set:", ntp.datetime)

requests = adafruit_requests.Session(pool, ssl_context=ssl.create_default_context())

# Release any existing displays
displayio.release_displays()

# Configure the RGB matrix
matrix = rgbmatrix.RGBMatrix(
    width=64,
    height=64,
    bit_depth=4,
    rgb_pins=[
        board.GP2,  # R1
        board.GP3,  # G1
        board.GP4,  # B1
        board.GP5,  # R2
        board.GP8,  # G2
        board.GP9,  # B2
    ],
    addr_pins=[
        board.GP10,   # A
        board.GP16,   # B
        board.GP18,   # C
        board.GP20,   # D
        board.GP22,  # E (needed for 64x64)
    ],
    clock_pin=board.GP11,
    latch_pin=board.GP12,
    output_enable_pin=board.GP13,
)

display = framebufferio.FramebufferDisplay(matrix)

def is_510_time():
    now = time.localtime()
    if now.tm_hour >= 6 and now.tm_hour < 9:
        return True
    return False

def fetch_and_update(ttc, dashboard, route):
    if route == "510":
        ttc.get_preds("N")
        dashboard.update_times(ttc.preds["N"], [])
    else:
        ttc.get_preds("E")
        ttc.get_preds("W")
        dashboard.update_times(ttc.preds["W"], ttc.preds["E"])

dashboard = Dashboard(display)
ttc = TTCClient(requests)

current_route = "510" if is_510_time() else "501"
dashboard.update_route(current_route)
fetch_and_update(ttc, dashboard, current_route)

weather = WeatherClient(requests)
dashboard.update_weather(weather.icon, weather.temp_in_deg)

dashboard.fade_in()

last_fetch = time.monotonic()
last_weather_fetch = time.monotonic()
wait_time = 60

while True:
    dashboard.tick()
    time.sleep(0.15)

    if time.monotonic() - last_fetch > wait_time:
        route = "510" if is_510_time() else "501"
        if route != current_route:
            dashboard.update_route(route)
            current_route = route
        fetch_and_update(ttc, dashboard, current_route)
        last_fetch = time.monotonic()

        if any(int(pred["seconds"]) < 60 for preds in ttc.preds.values() for pred in preds):
            wait_time = 20
        elif any(int(pred["minutes"]) <= 2 for preds in ttc.preds.values() for pred in preds):
            wait_time = 30
        else:
            wait_time = 60

    if time.monotonic() - last_weather_fetch > 300:  # every 5 min
        weather.update_weather()
        dashboard.update_weather(weather.icon, weather.temp_in_deg)
        last_weather_fetch = time.monotonic()