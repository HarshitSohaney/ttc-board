import displayio
import terminalio
from adafruit_display_text import label, bitmap_label


class Dashboard:
    def __init__(self, display):
        self.display = display
        self.display.brightness = 0

        self.dashboard_group = displayio.Group()
        self.display.root_group = self.dashboard_group

        # TTC logo - top left
        ttc_logo_bmp = displayio.OnDiskBitmap("/bmps/Ttc 3.bmp")
        ttc_grid = displayio.TileGrid(
            ttc_logo_bmp, pixel_shader=ttc_logo_bmp.pixel_shader,
            x=3
        )
        self.dashboard_group.append(ttc_grid)

        # Route label below logo
        self.route_label = label.Label(
            terminalio.FONT, text="501", color=0xFF0000, x=4, y=18
        )
        self.dashboard_group.append(self.route_label)

        # Direction labels
        self.dir1_label = label.Label(
            terminalio.FONT, text="W", color=0xFF0000, x=1, y=40
        )
        self.dashboard_group.append(self.dir1_label)

        self.dir2_label = label.Label(
            terminalio.FONT, text="E", color=0xFF0000, x=1, y=52
        )
        self.dashboard_group.append(self.dir2_label)

        # Pre-create time labels with placeholder text
        self.w_time1 = label.Label(
            terminalio.FONT, text="--", color=0xFFFFFF, x=7, y=40
        )
        self.w_time2 = label.Label(
            terminalio.FONT, text="--", color=0xFFFFFF, x=26, y=40
        )
        self.w_time3 = label.Label(
            terminalio.FONT, text="--", color=0xFFFFFF, x=45, y=40
        )
        self.e_time1 = label.Label(
            terminalio.FONT, text="--", color=0xFFFFFF, x=7, y=52
        )
        self.e_time2 = label.Label(
            terminalio.FONT, text="--", color=0xFFFFFF, x=26, y=52
        )
        self.e_time3 = label.Label(
            terminalio.FONT, text="--", color=0xFFFFFF, x=45, y=52
        )

        self.dashboard_group.append(self.w_time1)
        self.dashboard_group.append(self.w_time2)
        self.dashboard_group.append(self.w_time3)
        self.dashboard_group.append(self.e_time1)
        self.dashboard_group.append(self.e_time2)
        self.dashboard_group.append(self.e_time3)

        # Weather widgets
        sun_bmp = displayio.OnDiskBitmap("/bmps/sun.bmp")
        self.weather_grid = displayio.TileGrid(sun_bmp, pixel_shader=sun_bmp.pixel_shader, x=47, y=2)
        self.dashboard_group.append(self.weather_grid)
        self.weather_icon_index = len(self.dashboard_group) - 1

        self.temp_label = label.Label(
            terminalio.FONT, text="--", color=0xFFFFFF, x=30, y=10
        )
        self.dashboard_group.append(self.temp_label)
        self.temp_label_index = len(self.dashboard_group) - 1

        self.animated = False
        self.num_frames = 1
        self.current_frame = 0

        # Message queue
        self.message_label = bitmap_label.Label(
            terminalio.FONT, text="", color=0xFFFF00,
            x=0, y=27, max_characters=10, animate_time=0.3
        )

        self.dashboard_group.append(self.message_label)

        # Night mode group
        self.night_group = displayio.Group()
        night_bmp = displayio.OnDiskBitmap("/bmps/night.bmp")
        night_grid = displayio.TileGrid(
            night_bmp, pixel_shader=night_bmp.pixel_shader,
            x=25, y=25  # center 14x14 on 64x64
        )
        self.night_group.append(night_grid)

        # Spotify mode group
        self.spotify_group = displayio.Group()
        palette = displayio.Palette(1)
        palette[0] = 0x000000
        bmp = displayio.Bitmap(1, 1, 1)
        self._spotify_grid = displayio.TileGrid(bmp, pixel_shader=palette)
        self.spotify_group.append(self._spotify_grid)

    def update_album_art(self, bmp_data):
        """Parse raw 64x64 256-color BMP bytes and display in-memory."""
        # Parse palette from BMP (starts at offset 54, 256 entries of 4 bytes BGRA)
        # Floor near-black to pure black (red LEDs are brighter, causing tint)
        # Boost saturation for lighter colors
        sat = 1.4
        black_floor = 20
        palette = displayio.Palette(256)
        for i in range(256):
            off = 54 + i * 4
            b, g, r = bmp_data[off], bmp_data[off + 1], bmp_data[off + 2]
            if max(r, g, b) < black_floor:
                r, g, b = 0, 0, 0
            else:
                avg = (r + g + b) // 3
                if avg > 40:
                    r = min(255, max(0, int(avg + (r - avg) * sat)))
                    g = min(255, max(0, int(avg + (g - avg) * sat)))
                    b = min(255, max(0, int(avg + (b - avg) * sat)))
            palette[i] = (r << 16) | (g << 8) | b

        # Parse pixel data (starts at offset 1078, bottom-up, 1 byte per pixel)
        bmp = displayio.Bitmap(64, 64, 256)
        for y in range(64):
            src_row = 1078 + (63 - y) * 64  # BMP is bottom-up
            for x in range(64):
                bmp[x, y] = bmp_data[src_row + x]

        new_grid = displayio.TileGrid(bmp, pixel_shader=palette, x=0, y=0)
        self.spotify_group[0] = new_grid
        self._spotify_grid = new_grid

    def _fmt_time(self, minutes_str):
        mins = int(minutes_str)
        if mins >= 100:
            return str(mins // 60) + "h"
        return minutes_str + "m"

    def update_message(self, text):
        self.message_label.text = text

    def update_route(self, route):
        self.route_label.text = route
        if route == "510":
            self.dir1_label.text = "N"
            self.dir2_label.text = ""
            self.e_time2.text = ""
            self.e_time1.text = ""
            self.e_time3.text = ""
        else:
            self.dir1_label.text = "W"
            self.dir2_label.text = "E"

    def update_times(self, dir1_preds, dir2_preds):
        if len(dir1_preds) >= 1:
            self.w_time1.text = self._fmt_time(dir1_preds[0]["minutes"])
        if len(dir1_preds) >= 2:
            self.w_time2.text = self._fmt_time(dir1_preds[1]["minutes"])
        if len(dir1_preds) >= 3:
            self.w_time3.text = self._fmt_time(dir1_preds[2]["minutes"])

        if len(dir2_preds) >= 1:
            self.e_time1.text = self._fmt_time(dir2_preds[0]["minutes"])
        if len(dir2_preds) >= 2:
            self.e_time2.text = self._fmt_time(dir2_preds[1]["minutes"])
        if len(dir2_preds) >= 3:
            self.e_time3.text = self._fmt_time(dir2_preds[2]["minutes"])

    def fade_in(self):
        import time
        for i in range(50):
            self.display.brightness = 0.01 * i
            time.sleep(0.05)

    def tick(self):
        self.message_label.update()
        if self.animated:
            self.current_frame = (self.current_frame + 1) % self.num_frames
            self.weather_grid[0] = self.current_frame

    def update_weather(self, new_icon, new_temp):
        new_bmp = displayio.OnDiskBitmap(f"/bmps/{new_icon}")

        if "sprite" in new_icon:
            grid = displayio.TileGrid(new_bmp, pixel_shader=new_bmp.pixel_shader,
                                        width=1, height=1,
                                        tile_width=16, tile_height=16, x=47, y=2)
            self.animated = True
            self.num_frames = 6 if "rain" in new_icon else 7
        else:
            grid = displayio.TileGrid(new_bmp, pixel_shader=new_bmp.pixel_shader, x=47, y=2)
            self.animated = False

        self.dashboard_group[self.weather_icon_index] = grid
        self.weather_grid = grid
        self.temp_label.text = str(round(new_temp))