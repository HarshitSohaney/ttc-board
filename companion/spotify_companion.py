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
# Pixel-art rendering. The art is reduced to a small palette, then drawn as a
# grid of BLOCK_SIZE x BLOCK_SIZE blocks, each filled with the most important
# colour in that region: the most common one, with vivid colours given extra
# weight so a bright feature isn't swallowed by a dark background.
# BLOCK_SIZE=8 gives an 8x8 grid; lower it (4, 2, 1) for more detail.
BLOCK_SIZE = int(getenv("BLOCK_SIZE", "8"))
PALETTE_COLORS = int(getenv("PALETTE_COLORS", "16"))
VIVID_WEIGHT = float(getenv("VIVID_WEIGHT", "1.0"))  # 0 = plain majority vote

# LED matrices are linear emitters, so sRGB values look blown out and washed
# towards white. Each colour's brightness is gamma-curved and capped, and all
# three channels are scaled by the same factor so hue and saturation survive.
GAMMA = float(getenv("GAMMA", "1.6"))
MAX_BRIGHTNESS = int(getenv("MAX_BRIGHTNESS", "160"))  # 0-255 cap on any channel
BLACK_POINT = int(getenv("BLACK_POINT", "20"))  # colours no brighter than this stay black
# MAX_BRIGHTNESS bounds the brightest pixel, not the light the whole panel emits:
# a pale album lights every LED near the cap. When the mean channel value over
# the whole image exceeds MEAN_BRIGHTNESS, every colour is dimmed by the same
# factor to bring it back down. 0 disables this.
MEAN_BRIGHTNESS = int(getenv("MEAN_BRIGHTNESS", "64"))
PANEL_STEP = 16  # the Pico runs the panel at bit_depth=4: 16 levels per channel

CACHE_PATH = ".spotify_token_cache"


def correct_color(r, g, b, scale=1.0):
    """Map an sRGB colour onto the panel's usable brightness range, keeping its hue.

    scale (0-1) dims the whole range, for images that are bright overall.
    """
    peak = max(r, g, b)
    if peak <= BLACK_POINT:
        return 0, 0, 0
    t = (peak - BLACK_POINT) / (255.0 - BLACK_POINT)
    # Pick the panel level for the brightest channel first, then place the
    # other channels relative to it. Rounding each channel on its own would
    # turn a dark warm grey into pure red at the lowest step.
    level = round((t ** GAMMA) * MAX_BRIGHTNESS * scale / PANEL_STEP)
    if level == 0:
        return 0, 0, 0
    return tuple(min(round(c / peak * level) * PANEL_STEP, 255) for c in (r, g, b))


def exposure_scale(corrected, pixels):
    """Factor (<= 1) that brings the image's mean panel brightness down to MEAN_BRIGHTNESS."""
    mean = sum(sum(corrected[i]) for i in pixels) / (3.0 * len(pixels))
    if MEAN_BRIGHTNESS <= 0 or mean <= MEAN_BRIGHTNESS:
        return 1.0
    return MEAN_BRIGHTNESS / mean


def vividness(rgb):
    """0 for black/grey, up to 1 for a bright saturated colour."""
    peak = max(rgb)
    if peak == 0:
        return 0.0
    return (peak - min(rgb)) / 255.0


def quantize_for_panel(img):
    """Return a 'P' image whose palette is PALETTE_COLORS distinct, panel-corrected colours.

    Quantizing in sRGB and correcting afterwards lets several source colours land
    on the same panel colour, wasting palette slots on duplicates. So quantize with
    more colours until PALETTE_COLORS distinct ones survive correction, then merge
    the rarest extras into their nearest kept colour.
    """
    n = PALETTE_COLORS
    while True:
        q = img.quantize(colors=n, method=Image.Quantize.MAXCOVERAGE, dither=Image.Dither.NONE)
        src = q.getpalette()
        pixels = list(q.getdata())
        corrected = {i: correct_color(*src[i * 3:i * 3 + 3]) for i in set(pixels)}
        scale = exposure_scale(corrected, pixels)
        if scale < 1.0:
            corrected = {i: correct_color(*src[i * 3:i * 3 + 3], scale=scale) for i in corrected}
        if len(set(corrected.values())) >= PALETTE_COLORS or n >= 256:
            break
        n = min(256, n * 2)

    usage = {}
    for i in pixels:
        usage[corrected[i]] = usage.get(corrected[i], 0) + 1
    keep = sorted(usage, key=usage.get, reverse=True)[:PALETTE_COLORS]

    def nearest(c):
        return min(keep, key=lambda k: sum((a - b) ** 2 for a, b in zip(c, k)))

    index = {c: keep.index(c if c in keep else nearest(c)) for c in usage}
    out = Image.new("P", q.size)
    out.putpalette([v for c in keep for v in c])
    out.putdata([index[corrected[i]] for i in pixels])
    return out


def pixelate(img):
    """Return a 64x64 'P' image: a BLOCK_SIZE grid of dominant panel colours."""
    img = img.resize((64, 64), Image.LANCZOS)
    # MAXCOVERAGE keeps small distinct colours that median cut would merge away.
    img = quantize_for_panel(img)
    if BLOCK_SIZE <= 1:
        return img
    palette = img.getpalette()
    weight = [1.0 + VIVID_WEIGHT * vividness(palette[i * 3:i * 3 + 3]) for i in range(len(palette) // 3)]
    px = img.load()
    for by in range(0, 64, BLOCK_SIZE):
        for bx in range(0, 64, BLOCK_SIZE):
            counts = {}
            for y in range(by, by + BLOCK_SIZE):
                for x in range(bx, bx + BLOCK_SIZE):
                    counts[px[x, y]] = counts.get(px[x, y], 0) + 1
            dominant = max(counts, key=lambda i: counts[i] * weight[i])
            for y in range(by, by + BLOCK_SIZE):
                for x in range(bx, bx + BLOCK_SIZE):
                    px[x, y] = dominant
    return img


def build_indexed_bmp(img):
    """Convert a PIL Image to a 64x64 256-color indexed BMP bytearray.

    Returns bytes compatible with displayio on the Pico (8-bit indexed BMP).
    """
    img = pixelate(img)

    palette = img.getpalette()  # flat list [R, G, B, R, G, B, ...], already panel-corrected
    palette += [0] * (256 * 3 - len(palette))  # pad if fewer than 256 colors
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
        r, g, b = palette[i * 3], palette[i * 3 + 1], palette[i * 3 + 2]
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
