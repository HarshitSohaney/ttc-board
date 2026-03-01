"""
Spotify Companion for TTC Dashboard
Polls Spotify for current playback, converts album art to 64x64 indexed BMP,
and pushes it to the Pico 2 W over HTTP.

Usage:
    pip install -r requirements.txt
    cp .env.example .env  # fill in your credentials
    python spotify_companion.py
"""

import io
import struct
import sys
import time

import requests
import spotipy
from dotenv import load_dotenv
from os import getenv
from PIL import Image
from spotipy.oauth2 import SpotifyOAuth

load_dotenv()

SPOTIFY_CLIENT_ID = getenv("SPOTIFY_CLIENT_ID")
SPOTIFY_CLIENT_SECRET = getenv("SPOTIFY_CLIENT_SECRET")
SPOTIFY_REDIRECT_URI = getenv("SPOTIFY_REDIRECT_URI", "http://localhost:8888/callback")
PICO_HOST = getenv("PICO_HOST")  # e.g. http://192.168.1.100
PICO_PASSCODE = getenv("PICO_PASSCODE")
POLL_INTERVAL = int(getenv("POLL_INTERVAL", "5"))

CACHE_PATH = ".spotify_token_cache"


def build_indexed_bmp(img):
    """Convert a PIL Image to a 64x64 256-color indexed BMP bytearray.

    Returns bytes compatible with displayio on the Pico (8-bit indexed BMP).
    """
    img = img.resize((64, 64), Image.LANCZOS)
    img = img.quantize(colors=256)

    palette = img.getpalette()  # flat list [R, G, B, R, G, B, ...]
    pixels = list(img.getdata())

    # BMP header constants
    palette_size = 256 * 4  # 256 colors * 4 bytes (BGRA)
    header_size = 14  # file header
    dib_size = 40  # BITMAPINFOHEADER
    row_bytes = 64  # 64 pixels * 8 bits / 8 = 64 bytes per row (already aligned to 4)
    pixel_data_size = row_bytes * 64
    file_size = header_size + dib_size + palette_size + pixel_data_size
    pixel_offset = header_size + dib_size + palette_size

    buf = io.BytesIO()

    # File header
    buf.write(b"BM")
    buf.write(struct.pack("<I", file_size))
    buf.write(struct.pack("<HH", 0, 0))  # reserved
    buf.write(struct.pack("<I", pixel_offset))

    # DIB header (BITMAPINFOHEADER)
    buf.write(struct.pack("<I", dib_size))
    buf.write(struct.pack("<i", 64))   # width
    buf.write(struct.pack("<i", 64))   # height (positive = bottom-up)
    buf.write(struct.pack("<HH", 1, 8))  # planes=1, bpp=8
    buf.write(struct.pack("<I", 0))    # compression (none)
    buf.write(struct.pack("<I", pixel_data_size))
    buf.write(struct.pack("<i", 2835))  # h resolution (72 DPI)
    buf.write(struct.pack("<i", 2835))  # v resolution
    buf.write(struct.pack("<I", 256))  # colors used
    buf.write(struct.pack("<I", 256))  # important colors

    # Palette (BGRA)
    for i in range(256):
        r = palette[i * 3]
        g = palette[i * 3 + 1]
        b = palette[i * 3 + 2]
        buf.write(struct.pack("BBBB", b, g, r, 0))

    # Pixel data (bottom-up, 1 byte per pixel)
    for y in range(63, -1, -1):
        row_start = y * 64
        for x in range(64):
            buf.write(struct.pack("B", pixels[row_start + x]))

    return buf.getvalue()


def download_image(url):
    """Download an image from a URL and return a PIL Image."""
    resp = requests.get(url, timeout=10)
    resp.raise_for_status()
    return Image.open(io.BytesIO(resp.content)).convert("RGB")


def push_to_pico(bmp_data):
    """POST album art BMP to the Pico."""
    resp = requests.post(
        f"{PICO_HOST}/spotify",
        data=bmp_data,
        headers={
            "Content-Type": "application/octet-stream",
            "X-Passcode": PICO_PASSCODE,
        },
        timeout=15,
    )
    if not resp.ok:
        print(f"[pico] Error {resp.status_code}: {resp.text}")
    resp.raise_for_status()
    return resp.json()


def clear_pico():
    """Send DELETE /spotify to return Pico to dashboard mode."""
    for attempt in range(3):
        try:
            resp = requests.delete(
                f"{PICO_HOST}/spotify",
                json={"passcode": PICO_PASSCODE},
                timeout=10,
            )
            resp.raise_for_status()
            print("[pico] Cleared spotify mode:", resp.json())
            return
        except Exception as e:
            print(f"[pico] Error clearing (attempt {attempt + 1}/3):", e)
            time.sleep(1)


def main():
    if not all([SPOTIFY_CLIENT_ID, SPOTIFY_CLIENT_SECRET, PICO_HOST, PICO_PASSCODE]):
        print("Missing required environment variables. Check your .env file.")
        sys.exit(1)

    sp = spotipy.Spotify(auth_manager=SpotifyOAuth(
        client_id=SPOTIFY_CLIENT_ID,
        client_secret=SPOTIFY_CLIENT_SECRET,
        redirect_uri=SPOTIFY_REDIRECT_URI,
        scope="user-read-playback-state",
        cache_path=CACHE_PATH,
    ))

    print(f"[spotify] Authenticated. Polling every {POLL_INTERVAL}s...")
    print(f"[pico] Target: {PICO_HOST}")

    last_track_id = None
    was_playing = False

    try:
        while True:
            try:
                playback = sp.current_playback()

                if playback and playback.get("is_playing"):
                    track = playback["item"]
                    track_id = track["id"]
                    track_name = track["name"]
                    artist = track["artists"][0]["name"]

                    if track_id != last_track_id:
                        print(f"[spotify] Now playing: {artist} - {track_name}")

                        images = track["album"]["images"]
                        # Pick smallest image >= 64px, or largest available
                        art_url = images[-1]["url"]  # smallest
                        for img_info in reversed(images):
                            if img_info["width"] >= 64:
                                art_url = img_info["url"]
                                break

                        img = download_image(art_url)
                        bmp_data = build_indexed_bmp(img)
                        print(f"[bmp] Generated {len(bmp_data)} bytes")
                        with open("debug_album.bmp", "wb") as f:
                            f.write(bmp_data)

                        result = push_to_pico(bmp_data)
                        print(f"[pico] {result}")

                        last_track_id = track_id
                        was_playing = True
                else:
                    if was_playing:
                        print("[spotify] Playback stopped")
                        clear_pico()
                        last_track_id = None
                        was_playing = False

            except spotipy.exceptions.SpotifyException as e:
                print(f"[spotify] API error: {e}")
            except requests.exceptions.RequestException as e:
                print(f"[network] Error: {e}")

            time.sleep(POLL_INTERVAL)

    except KeyboardInterrupt:
        print("\n[exit] Shutting down...")
        if was_playing:
            clear_pico()
        print("[exit] Done")


if __name__ == "__main__":
    main()
