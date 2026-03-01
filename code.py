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
import hashlib
import adafruit_requests
import adafruit_connection_manager
from adafruit_httpserver import Server, Request, Response
from message_queue import MessageQueue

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

server = Server(pool, debug=True)
mq = MessageQueue()
message_passcode_hash = getenv("MESSAGE_PASSCODE_HASH")

def check_passcode(body):
    passcode = body.get("passcode", "")
    h = hashlib.new("sha256")
    h.update(passcode.encode())
    hex_str = "".join("{:02x}".format(b) for b in h.digest())
    return hex_str == message_passcode_hash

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

@server.route("/message", methods=["POST"])
def post_message(request: Request):
    body = request.json()

    if not check_passcode(body):
        return Response(request, json.dumps({"error": "unauthorized"}), content_type="application/json", status=(401, "Unauthorized"))

    # Force message: display immediately for a duration
    if body.get("force"):
        duration = body.get("duration")
        text = body.get("message")
        if not text or not duration:
            return Response(request, json.dumps({"error": "force requires 'message' and 'duration'"}), content_type="application/json", status=(400, "Bad Request"))
        msg = mq.force(text, int(duration))
        return Response(request, json.dumps(msg), content_type="application/json", status=(201, "Created"))

    # Scheduled message
    text = body.get("message")
    start = body.get("start")
    end = body.get("end")
    if not all([text, start, end]):
        return Response(request, json.dumps({"error": "missing 'message', 'start', or 'end'"}), content_type="application/json", status=(400, "Bad Request"))

    try:
        msg, conflict = mq.add(text, start, end)
    except ValueError as e:
        return Response(request, json.dumps({"error": str(e)}), content_type="application/json", status=(400, "Bad Request"))

    if conflict:
        return Response(request, json.dumps({"error": "overlap", "conflict": conflict}), content_type="application/json", status=(409, "Conflict"))

    return Response(request, json.dumps(msg), content_type="application/json", status=(201, "Created"))

@server.route("/messages", methods=["GET"])
def get_messages(request: Request):
    messages = mq.get_all()
    return Response(request, json.dumps({"messages": messages, "count": len(messages)}), content_type="application/json", status=(200, "OK"))

@server.route("/message", methods=["DELETE"])
def delete_message(request: Request):
    body = request.json()

    if not check_passcode(body):
        return Response(request, json.dumps({"error": "unauthorized"}), content_type="application/json", status=(401, "Unauthorized"))

    msg_id = body.get("id")
    if not msg_id:
        return Response(request, json.dumps({"error": "missing 'id'"}), content_type="application/json", status=(400, "Bad Request"))

    removed = mq.delete(msg_id)
    if not removed:
        return Response(request, json.dumps({"error": "not found"}), content_type="application/json", status=(404, "Not Found"))

    return Response(request, json.dumps({"deleted": removed["id"]}), content_type="application/json", status=(200, "OK"))

server.start(str(wifi.radio.ipv4_address))
print("Server listening at", wifi.radio.ipv4_address)

current_message_id = None
current_message_text = None
last_fetch = time.monotonic()
last_weather_fetch = time.monotonic()
wait_time = 60

# Mode state machine
current_mode = "dashboard"
previous_mode = None
spotify_start_time = 0
SPOTIFY_TIMEOUT = 6 * 3600
NIGHT_START = int(getenv("NIGHT_START_HOUR") or "22")
NIGHT_END = int(getenv("NIGHT_END_HOUR") or "6")

def check_passcode_header(request):
    passcode = request.headers.get("X-Passcode", "")
    h = hashlib.new("sha256")
    h.update(passcode.encode())
    hex_str = "".join("{:02x}".format(b) for b in h.digest())
    return hex_str == message_passcode_hash

def resolve_mode():
    global current_mode, spotify_start_time
    if current_mode == "spotify":
        if time.monotonic() - spotify_start_time < SPOTIFY_TIMEOUT:
            return "spotify"
        current_mode = "dashboard"
    hour = time.localtime().tm_hour
    if hour >= NIGHT_START or hour < NIGHT_END:
        return "night"
    return "dashboard"

@server.route("/spotify", methods=["POST"])
def post_spotify(request: Request):
    global current_mode, spotify_start_time
    if not check_passcode_header(request):
        return Response(request, json.dumps({"error": "unauthorized"}), content_type="application/json", status=(401, "Unauthorized"))
    body = request.body
    print("[spotify] Received", len(body), "bytes")
    try:
        dashboard.update_album_art(body)
        print("[spotify] Album art updated")
        current_mode = "spotify"
        spotify_start_time = time.monotonic()
        return Response(request, json.dumps({"status": "ok", "mode": "spotify"}), content_type="application/json", status=(200, "OK"))
    except Exception as e:
        print("[spotify] ERROR:", type(e).__name__, e)
        return Response(request, json.dumps({"error": str(e)}), content_type="application/json", status=(500, "Internal Server Error"))

@server.route("/spotify", methods=["DELETE"])
def delete_spotify(request: Request):
    global current_mode
    body = request.json()
    if not check_passcode(body):
        return Response(request, json.dumps({"error": "unauthorized"}), content_type="application/json", status=(401, "Unauthorized"))
    current_mode = "dashboard"
    return Response(request, json.dumps({"status": "ok", "mode": "dashboard"}), content_type="application/json", status=(200, "OK"))

@server.route("/mode", methods=["GET"])
def get_mode(request: Request):
    mode = resolve_mode()
    return Response(request, json.dumps({"mode": mode}), content_type="application/json", status=(200, "OK"))

while True:
    try:
        server.poll()
    except OSError as e:
        print("[server] error:", e)

    mode = resolve_mode()

    # Handle mode transitions
    if mode != previous_mode:
        print("[mode]", previous_mode, "->", mode)
        if mode == "dashboard":
            display.root_group = dashboard.dashboard_group
            display.brightness = 0.5
        elif mode == "night":
            display.root_group = dashboard.night_group
            display.brightness = 0.05
        elif mode == "spotify":
            display.root_group = dashboard.spotify_group
            display.brightness = 0.5
        previous_mode = mode

    # Only run dashboard logic when in dashboard mode
    if mode == "dashboard":
        active = mq.get_active(time.time())
        if active and (active["id"] != current_message_id or active["text"] != current_message_text):
            dashboard.update_message(active["text"])
            current_message_id = active["id"]
            current_message_text = active["text"]
        elif not active and current_message_id:
            dashboard.update_message("")
            current_message_id = None
            current_message_text = None

        dashboard.tick()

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

    time.sleep(0.15)