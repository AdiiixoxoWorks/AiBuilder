"""Clearly labelled simulated backend. It draws a fake game screen and never touches the OS UI.

It exists for automated tests, UI development and demos without Minecraft. Every screenshot it
produces carries a visible SIMULATED BACKEND watermark and the UI labels it as simulated.
"""
from __future__ import annotations

import math
import re
import threading
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from .base import AutomationBackend, BoundsError, ScreenCaptureError

FAKE_CALIBRATION = {
    "creative_search": {"x": 0.42, "y": 0.16},
    "creative_first_result": {"x": 0.2, "y": 0.32},
}
WIDTH, HEIGHT = 1280, 720
DEFAULT_HOTBAR = [
    ("bricks", "STONE BRICK"),
    ("planks", "DARK OAK"),
    ("log", "DARK LOG"),
    ("stairs", "STAIRS"),
    ("glass", "GLASS"),
    ("lantern", "LANTERN"),
    ("slab", "SLAB"),
    ("", ""),
    ("", ""),
]


def _font(size: int) -> ImageFont.ImageFont:
    for path in (
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/Library/Fonts/Arial.ttf",
    ):
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            continue
    return ImageFont.load_default()


class FakeBackend(AutomationBackend):
    name = "fake"
    simulated = True
    label = "Simulated backend (no real Minecraft input)"

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._frame = 0
        self.cursor = [WIDTH // 2, HEIGHT // 2]
        self.hotbar: list[tuple[str, str]] = list(DEFAULT_HOTBAR)
        self.selected_slot = 1
        self.inventory_open = False
        self.search_focused = False
        self.search_query = ""
        self.hover_first_result = False
        self.placed_blocks = 0
        self.removed_blocks = 0
        self.yaw_offset = 0.0
        self.pitch_offset = 0.0
        self.held_keys: set[str] = set()
        self.key_down_events: list[str] = []
        self.key_up_events: list[str] = []
        self.mouse_down_events: list[str] = []
        self.mouse_up_events: list[str] = []
        self.frontmost = {"name": "FakeController", "bundle_id": "local.minecraft-builder.fake", "pid": 0, "is_game": True}
        self._failsafe_callback = None

    # ---- screen ------------------------------------------------------------
    def _is_focus_point(self, px: float, py: float) -> bool:
        cx, cy = WIDTH * FAKE_CALIBRATION["creative_search"]["x"], HEIGHT * FAKE_CALIBRATION["creative_search"]["y"]
        return abs(px - cx) <= 170 and abs(py - cy) <= 24

    def _is_result_point(self, px: float, py: float) -> bool:
        cx, cy = WIDTH * FAKE_CALIBRATION["creative_first_result"]["x"], HEIGHT * FAKE_CALIBRATION["creative_first_result"]["y"]
        return abs(px - cx) <= 44 and abs(py - cy) <= 44

    def capture(self) -> Image.Image:
        with self._lock:
            self._frame += 1
            img = Image.new("RGB", (WIDTH, HEIGHT), (13, 16, 24))
            d = ImageDraw.Draw(img)
            f_small = _font(15)
            f_mono = _font(13)
            f_big = _font(24)
            # Sky gradient.
            horizon = int(HEIGHT * 0.52 + self.pitch_offset)
            for y in range(0, horizon, 4):
                t = y / max(1, horizon)
                c = (int(18 + 36 * t), int(22 + 38 * t), int(38 + 54 * t))
                d.rectangle([0, y, WIDTH, y + 4], fill=c)
            # Sun / horizon glow.
            d.ellipse([WIDTH * 0.72, horizon * 0.35, WIDTH * 0.72 + 90, horizon * 0.35 + 90], fill=(210, 100, 92))
            # Ground.
            d.rectangle([0, horizon, WIDTH, HEIGHT], fill=(27, 45, 34))
            for i in range(-12, 13):
                gx = WIDTH / 2 + self.yaw_offset * 1.8 + i * 96
                d.line([(gx, horizon), (WIDTH / 2 + i * 260, HEIGHT)], fill=(40, 62, 46), width=2)
            for i in range(1, 7):
                gy = horizon + (HEIGHT - horizon) * (i / 7) ** 1.6
                d.line([(0, gy), (WIDTH, gy)], fill=(40, 62, 46), width=1)

            # Placed blocks: deterministic rows of block tiles.
            colors = [(122, 122, 124), (92, 62, 36), (62, 44, 28), (140, 46, 46), (132, 130, 126), (210, 166, 80)]
            visible = min(self.placed_blocks, 48)
            for i in range(visible):
                row = i // 8
                col = i % 8
                x = WIDTH // 2 - 360 + col * 92 + (row % 2) * 14
                y = horizon + 40 - row * 34
                shade = colors[i % len(colors)]
                d.polygon([(x, y), (x + 42, y - 18), (x + 84, y), (x + 84, y + 30), (x + 42, y + 48), (x, y + 30)], fill=shade, outline=(20, 20, 22))
                d.line([(x, y), (x + 42, y + 18), (x + 84, y)], fill=(235, 225, 215), width=2)
                d.line([(x + 42, y + 18), (x + 42, y + 48)], fill=(25, 25, 28), width=2)

            # Crosshair.
            cx, cy = WIDTH // 2, int(HEIGHT * 0.46)
            d.line([(cx - 14, cy), (cx - 4, cy)], fill=(255, 255, 255), width=2)
            d.line([(cx + 4, cy), (cx + 14, cy)], fill=(255, 255, 255), width=2)
            d.line([(cx, cy - 14), (cx, cy - 4)], fill=(255, 255, 255), width=2)
            d.line([(cx, cy + 4), (cx, cy + 14)], fill=(255, 255, 255), width=2)

            # Watermark.
            d.rectangle([18, 16, 390, 48], fill=(120, 14, 24), outline=(255, 78, 96))
            d.text((28, 25), "SIMULATED BACKEND — NO REAL MINECRAFT", font=f_mono, fill=(255, 235, 235))
            d.text((WIDTH - 330, 22), f"FakeController · frame {self._frame}", font=f_mono, fill=(180, 190, 200))
            d.text((28, 58), "For tests and UI demos only. No OS input is sent.", font=f_small, fill=(185, 190, 198))

            # HUD labels.
            d.text((28, HEIGHT - 46), "HP [♥♥♥♥♥♥♥♥♥♥]   FOOD [♥♥♥♥♥♥♥♥♥♥]   (simulated HUD)", font=f_small, fill=(240, 240, 240))
            d.text((28, HEIGHT - 24), f"Blocks placed (simulated): {self.placed_blocks}   yaw {int(self.yaw_offset)}   pitch {int(self.pitch_offset)}", font=f_mono, fill=(190, 200, 210))

            # Hotbar.
            slot_w, gap = 58, 4
            total = 9 * slot_w + 8 * gap
            start_x = WIDTH // 2 - total // 2
            y0 = HEIGHT - 92
            for idx in range(9):
                x0 = start_x + idx * (slot_w + gap)
                selected = idx + 1 == self.selected_slot
                d.rectangle([x0, y0, x0 + slot_w, y0 + slot_w], fill=(26, 28, 34), outline=(255, 255, 255) if selected else (86, 88, 96), width=4 if selected else 2)
                d.text((x0 + 4, y0 + 3), str(idx + 1), font=f_mono, fill=(200, 200, 205))
                tag, label = self.hotbar[idx]
                if label:
                    d.text((x0 + 5, y0 + 36), label[:7], font=f_mono, fill=(255, 190, 170) if selected else (205, 210, 218))
                    d.rectangle([x0 + 18, y0 + 16, x0 + 40, y0 + 31], fill=colors[idx % len(colors)], outline=(230, 230, 230))

            if self.inventory_open:
                d.rectangle([0, 60, WIDTH, HEIGHT - 100], fill=(10, 11, 15))
                d.rectangle([WIDTH // 2 - 430, 86, WIDTH // 2 + 430, HEIGHT - 130], fill=(25, 27, 34), outline=(94, 97, 108), width=2)
                d.text((WIDTH // 2 - 410, 100), "CREATIVE INVENTORY — SIMULATED", font=f_big, fill=(245, 240, 235))
                sx, sy = WIDTH * FAKE_CALIBRATION["creative_search"]["x"], HEIGHT * FAKE_CALIBRATION["creative_search"]["y"]
                d.rectangle([sx - 160, sy - 20, sx + 160, sy + 20], fill=(10, 11, 14), outline=(255, 82, 100) if self.search_focused else (140, 144, 156), width=2)
                shown = self.search_query if self.search_query else "Search items…"
                d.text((sx - 148, sy - 9), shown[:34], font=f_small, fill=(240, 240, 240) if self.search_query else (130, 134, 142))
                # Results grid.
                rx, ry = WIDTH * FAKE_CALIBRATION["creative_first_result"]["x"], HEIGHT * FAKE_CALIBRATION["creative_first_result"]["y"]
                if self.search_query:
                    d.rectangle([rx - 32, ry - 32, rx + 32, ry + 32], fill=(54, 34, 38), outline=(255, 82, 100) if self.hover_first_result else (150, 150, 160), width=3)
                    d.rectangle([rx - 16, ry - 10, rx + 16, ry + 16], fill=(168, 116, 112), outline=(240, 230, 220))
                    d.text((rx - 70, ry + 40), self.search_query[:16], font=f_mono, fill=(230, 220, 218))
                else:
                    d.text((rx - 90, ry - 10), "Type to search…", font=f_small, fill=(120, 124, 134))
                d.text((WIDTH // 2 - 410, HEIGHT - 180), "Fake controls: E opens this panel · type search · hover first result · press 1–9 · Esc closes", font=f_small, fill=(160, 166, 178))
            return img

    # ---- backend API -------------------------------------------------------
    def size(self) -> tuple[int, int]:
        return WIDTH, HEIGHT

    def position(self) -> tuple[int, int]:
        with self._lock:
            return self.cursor[0], self.cursor[1]

    def move_to(self, x: int, y: int) -> None:
        if not (0 <= x < WIDTH and 0 <= y < HEIGHT):
            raise BoundsError("Pointer target is outside the simulated screen")
        with self._lock:
            self.cursor = [int(x), int(y)]
            self._update_hover()

    def move_rel(self, dx: int, dy: int) -> None:
        with self._lock:
            nx, ny = self.cursor[0] + dx, self.cursor[1] + dy
            if not (0 <= nx < WIDTH and 0 <= ny < HEIGHT):
                raise BoundsError("Relative pointer move would leave the simulated screen")
            self.cursor = [nx, ny]
            if self.inventory_open:
                self._update_hover()
            else:
                self.yaw_offset += dx * 0.18
                self.pitch_offset = max(-120, min(120, self.pitch_offset + dy * 0.12))

    def _update_hover(self) -> None:
        self.hover_first_result = self._is_result_point(self.cursor[0], self.cursor[1])
        if self._is_focus_point(self.cursor[0], self.cursor[1]):
            self.search_focused = True

    def mouse_down(self, button: str) -> None:
        if button not in ("left", "right"):
            raise BoundsError("Unsupported simulated mouse button")
        with self._lock:
            self.mouse_down_events.append(button)
            if self.inventory_open:
                # In the simulated inventory a left click on the search box focuses it.
                if button == "left" and self._is_focus_point(self.cursor[0], self.cursor[1]):
                    self.search_focused = True
                elif button == "left" and self.hover_first_result:
                    self.search_focused = False
                return
            if button == "right":
                self.placed_blocks += 1
            elif button == "left":
                self.placed_blocks = max(0, self.placed_blocks - 1)
                self.removed_blocks += 1

    def mouse_up(self, button: str) -> None:
        with self._lock:
            self.mouse_up_events.append(button)

    def key_down(self, key: str) -> None:
        with self._lock:
            self.key_down_events.append(key)
            self.held_keys.add(key)
            if key == "e":
                self.inventory_open = not self.inventory_open
                self.search_focused = False
                self.hover_first_result = False
                self._update_hover()
            elif key == "esc" and self.inventory_open:
                self.inventory_open = False
                self.search_focused = False
                self.hover_first_result = False
            elif key == "backspace" and self.inventory_open and self.search_focused:
                self.search_query = self.search_query[:-1]
            elif key.isdigit() and key != "0":
                slot = int(key)
                if self.inventory_open:
                    # Hovering a search result and pressing 1-9 assigns it to that hotbar slot
                    # (the same primitive the controller uses). Otherwise digits edit the search box.
                    if self.hover_first_result and self.search_query:
                        self.hotbar[slot - 1] = (f"item{slot}", self.search_query[:24])
                        self.selected_slot = slot
                        self.search_focused = False
                    elif self.search_focused:
                        self.search_query += key
                else:
                    self.selected_slot = slot
            elif key == "space" and not self.inventory_open:
                self.pitch_offset = max(-120, min(120, self.pitch_offset - 6))

    def key_up(self, key: str) -> None:
        with self._lock:
            self.key_up_events.append(key)
            self.held_keys.discard(key)

    def type_text(self, text: str) -> None:
        if not re.match(r"^[a-z0-9 _\-]{1,40}$", text):
            raise BoundsError("Simulated search text is not allowlisted")
        with self._lock:
            if self.inventory_open and self.search_focused:
                self.search_query = (self.search_query + text)[:40]
                self._update_hover()

    def frontmost_app(self) -> dict[str, Any]:
        return dict(self.frontmost)

    def permissions(self) -> dict[str, Any]:
        return {"screen_recording": True, "accessibility": True, "platform": "simulated", "supported": True, "simulated": True}
