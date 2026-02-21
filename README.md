# TTC Dashboard - 64x64 LED Matrix

Real-time TTC streetcar arrivals + weather on a 64x64 RGB LED matrix.
Raspberry Pi Pico 2 W, CircuitPython 10.1.0.

## Layout

```
+-------------------------------+
|  TTC LOGO   |  [weather] temp |  rows 0-31
|  501        |                 |
+-------------------------------+
|  W   3m    8m                 |  rows 32-63
|  E   5m   12m                |
+-------------------------------+
```

## Files

- `code.py` — main entry: WiFi, NTP, matrix setup, main loop
- `dashboard.py` — display layout, labels, weather icon swapping + animation
- `ttc_client.py` — fetches real-time predictions from UMO IQ API
- `weather_client.py` — fetches weather from OpenWeatherMap API

## BMPs (`/bmps/`)

All must be **indexed-color BMP** (not 24-bit RGB) for `displayio.OnDiskBitmap`.
Convert with: `convert input.png -colors 16 -type palette BMP3:output.bmp`

- `Ttc 3.bmp` — TTC logo, top-left
- `sun.bmp`, `cloudy.bmp`, `partly_sunny.bmp`, `night.bmp` — static weather (14x14)
- `rain_sprite.bmp` — 48x32, 6 frames of 16x16 (3x2 grid)
- `snow_sprite.bmp` — 48x48, 7 frames of 16x16 (3x3 grid, last 2 empty)

## settings.toml

```toml
CIRCUITPY_WIFI_SSID = "your_wifi"
CIRCUITPY_WIFI_PASSWORD = "your_password"
OPENWEATHER_API_KEY = "your_key"
OPENWEATHER_LAT = "43.6459328"
OPENWEATHER_LON = "-79.4024385"
TTC_STOP = "queen_and_augusta"
```

Get a free API key at https://openweathermap.org/api

## Required Libraries (`/lib/`)

From the CircuitPython 10.x bundle (https://circuitpython.org/libraries):

- `adafruit_display_text/` (folder)
- `adafruit_requests.mpy`
- `adafruit_connection_manager.mpy`
- `adafruit_ntp.mpy`
- `adafruit_ticks.mpy`

## APIs

- **TTC arrivals**: UMO IQ JSON feed (no key needed)
  - Eastbound stop tag: `8269`, Westbound: `3624` (Queen St West at Augusta Ave, route 501)
  - `https://retro.umoiq.com/service/publicJSONFeed?command=predictions&a=ttc&r=501&s={tag}`
- **Weather**: OpenWeatherMap `/data/2.5/weather` (free tier, 1000 calls/day)

## Refresh Rates

- TTC predictions: every 60 seconds
- Weather: every 5 minutes
- Animation tick: every 150ms

## Serial Console

```bash
screen /dev/tty.usbmodem* 115200
```