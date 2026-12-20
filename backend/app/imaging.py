"""Pillow-only image analysis, colour suggestions and screenshot comparison."""
from __future__ import annotations

import colorsys
import hashlib
import io
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageStat

ALLOWED_FORMATS = {"PNG": ("image/png", ".png"), "JPEG": ("image/jpeg", ".jpg"), "WEBP": ("image/webp", ".webp")}
MAX_MODEL_IMAGE_SIDE = 1024


@dataclass
class ImageAnalysis:
    width: int
    height: int
    format: str
    mean_brightness: float  # 0..1
    dominant_colors: list[dict[str, Any]]  # [{"hex": "#..", "rgb": [r,g,b], "share": 0.0..1.0}]
    orientation: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "width": self.width,
            "height": self.height,
            "format": self.format,
            "mean_brightness": round(self.mean_brightness, 3),
            "dominant_colors": self.dominant_colors,
            "orientation": self.orientation,
        }

    def as_evidence(self, filename: str) -> str:
        palette = ", ".join(f"{c['hex']} ({round(c['share'] * 100)}%)" for c in self.dominant_colors[:5])
        return (
            f"Image '{filename}': {self.width}×{self.height} {self.format}, {self.orientation}; "
            f"average brightness {round(self.mean_brightness * 100)}%; dominant colors {palette}."
        )


def validate_image_bytes(data: bytes) -> tuple[Image.Image, str]:
    """Validate uploaded bytes. Returns (RGB image, PIL format). Raises ValueError when invalid."""
    if not data:
        raise ValueError("Image file is empty")
    try:
        with Image.open(io.BytesIO(data)) as probe:
            fmt = (probe.format or "").upper()
            if fmt not in ALLOWED_FORMATS:
                raise ValueError("Only PNG, JPEG and WebP images are supported")
            probe.verify()
        img = Image.open(io.BytesIO(data))
        img.load()
        return img.convert("RGB"), fmt
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Could not read image: {type(exc).__name__}") from exc


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def analyze_image(data_or_path: bytes | Path | str) -> ImageAnalysis:
    if isinstance(data_or_path, (str, Path)):
        data = Path(data_or_path).read_bytes()
    else:
        data = data_or_path
    img, fmt = validate_image_bytes(data)
    width, height = img.size
    thumb = img.copy()
    thumb.thumbnail((96, 96))
    gray = thumb.convert("L")
    mean_brightness = ImageStat.Stat(gray).mean[0] / 255.0
    # Quantize opaque image to a few dominant colors.
    small = img.copy()
    small.thumbnail((128, 128))
    quant = small.quantize(colors=6, method=Image.Quantize.MEDIANCUT)
    palette = quant.getpalette() or []
    counts = sorted(quant.getcolors() or [], reverse=True)
    total = sum(c for c, _ in counts) or 1
    colors: list[dict[str, Any]] = []
    for count, index in counts[:6]:
        rgb = tuple(palette[index * 3 : index * 3 + 3]) if len(palette) >= index * 3 + 3 else (128, 128, 128)
        colors.append(
            {
                "hex": "#%02x%02x%02x" % rgb,
                "rgb": [int(v) for v in rgb],
                "share": round(count / total, 3),
            }
        )
    if width > height * 1.15:
        orientation = "landscape"
    elif height > width * 1.15:
        orientation = "portrait"
    else:
        orientation = "square-ish"
    return ImageAnalysis(width, height, fmt, mean_brightness, colors, orientation)


def prepare_for_model(data: bytes, max_side: int = MAX_MODEL_IMAGE_SIDE) -> tuple[bytes, str]:
    """Resize/re-encode an image as JPEG for optional vision providers."""
    img, _fmt = validate_image_bytes(data)
    img.thumbnail((max_side, max_side))
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=82, optimize=True)
    return out.getvalue(), "image/jpeg"


def is_saturated(rgb: tuple[int, int, int]) -> bool:
    h, s, v = colorsys.rgb_to_hsv(rgb[0] / 255, rgb[1] / 255, rgb[2] / 255)
    return s > 0.35


# ---- screenshot comparison ------------------------------------------------


def _pair(a: Image.Image, b: Image.Image) -> tuple[Image.Image, Image.Image]:
    a = a.convert("RGB")
    b = b.convert("RGB")
    if a.size != b.size:
        b = b.resize(a.size)
    return a, b


def difference_score(before: Image.Image, after: Image.Image) -> float:
    """Mean absolute per-channel difference in 0..1 over a small thumbnail."""
    a, b = _pair(before, after)
    a.thumbnail((64, 64))
    b = b.resize(a.size)
    stat = ImageStat.Stat(ImageChops.difference(a, b))
    return sum(stat.mean) / (3 * 255.0)


def changed_fraction(
    before: Image.Image,
    after: Image.Image,
    *,
    box: tuple[float, float, float, float] | None = None,
    pixel_threshold: int = 24,
) -> float:
    """Fraction of pixels that changed by more than a threshold, optionally in a relative box."""
    a, b = _pair(before, after)
    if box is not None:
        w, h = a.size
        x0, y0, x1, y1 = box
        region = (int(w * x0), int(h * y0), int(w * x1), int(h * y1))
        a, b = a.crop(region), b.crop(region)
    diff = ImageChops.difference(a, b).convert("L")
    hist = diff.histogram()
    changed = sum(hist[pixel_threshold:])
    total = max(1, diff.width * diff.height)
    return changed / total


def coarsened_signature(img: Image.Image, size: int = 16) -> list[float]:
    g = img.convert("L").resize((size, size))
    return [round(v / 255.0, 3) for v in g.getdata()]


def signature_diff(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 1.0
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def image_sha256(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG")
    return sha256_bytes(buf.getvalue())


def save_jpeg(img: Image.Image, path: Path, quality: int = 86) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(path, format="JPEG", quality=quality, optimize=True)
