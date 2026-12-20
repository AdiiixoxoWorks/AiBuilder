"""Runtime configuration. Secrets are never stored here."""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path


def default_data_dir() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "MinecraftBuilderAI"
    return Path.home() / ".local" / "share" / "minecraft-builder-ai"


def default_frontend_dist() -> Path:
    here = Path(__file__).resolve()
    candidates = [
        here.parents[2] / "frontend" / "dist",
        Path.cwd() / "frontend" / "dist",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


@dataclass
class AppConfig:
    data_dir: Path = field(default_factory=default_data_dir)
    frontend_dist: Path = field(default_factory=default_frontend_dist)
    host: str = "127.0.0.1"
    port: int = 8765
    dev_mode: bool = False
    dev_origins: list[str] = field(default_factory=list)
    backend: str = "macos"  # "macos" or "fake"; "auto" falls back to fake only when requested
    pairing_code: str | None = None
    ws_grace_seconds: float = 6.0
    screenshot_min_interval: float = 0.7
    screenshot_retention: int = 80
    hotkey: str = "<ctrl>+<alt>+<cmd>+s"
    game_app_names: tuple[str, ...] = ("Minecraft", "Blockintosh", "wine")
    external_images_allowed_default: bool = False
    provider_timeout_seconds: float = 45.0
    pairing_ttl_hours: int = 24
    max_upload_bytes: int = 8 * 1024 * 1024
    max_uploads_per_project: int = 8
    scene_change_threshold: float = 0.11
    verification_diff_threshold: float = 0.0015
    default_vision_insufficient_confidence: float = 0.55

    @property
    def db_path(self) -> Path:
        return self.data_dir / "mcb.sqlite3"

    @property
    def projects_dir(self) -> Path:
        return self.data_dir / "projects"

    @property
    def screenshots_dir(self) -> Path:
        return self.data_dir / "screenshots"

    def ensure_dirs(self) -> None:
        for path in (self.data_dir, self.projects_dir, self.screenshots_dir):
            path.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(path, 0o700)
            except OSError:
                pass

    @classmethod
    def load(cls) -> "AppConfig":
        """Load non-secret settings from environment variables."""
        data_dir = Path(os.environ.get("MCB_DATA_DIR", str(default_data_dir()))).expanduser()
        backend = os.environ.get("MCB_BACKEND", "macos").lower()
        if backend not in ("macos", "fake"):
            backend = "macos"
        dev_origins_raw = os.environ.get("MCB_DEV_ORIGINS", "")
        origins = [o.strip().rstrip("/") for o in dev_origins_raw.split(",") if o.strip()]
        app_names_raw = os.environ.get("MCB_GAME_APP_NAMES", "Minecraft,Blockintosh,wine")
        app_names = tuple(n.strip() for n in app_names_raw.split(",") if n.strip()) or ("Minecraft", "Blockintosh", "wine")
        return cls(
            data_dir=data_dir,
            frontend_dist=Path(os.environ.get("MCB_FRONTEND_DIST", str(default_frontend_dist()))),
            host="127.0.0.1",
            port=int(os.environ.get("MCB_PORT", "8765")),
            dev_mode=os.environ.get("MCB_DEV", "0") == "1",
            dev_origins=origins,
            backend=backend,
            pairing_code=os.environ.get("MCB_PAIRING_CODE") or None,
            game_app_names=app_names,
            hotkey=os.environ.get("MCB_HOTKEY", "<ctrl>+<alt>+<cmd>+s"),
        )
