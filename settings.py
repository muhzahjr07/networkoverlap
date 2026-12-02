"""Persistent JSON settings for NetworkOverlap."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import sys
from typing import Optional


def get_config_path() -> Path:
    """Return a persistent config.json path that works both in dev and frozen PyInstaller EXE."""
    if getattr(sys, "frozen", False):
        appdata = os.environ.get("APPDATA")
        if appdata:
            cfg_dir = Path(appdata) / "NetworkOverlap"
            cfg_dir.mkdir(parents=True, exist_ok=True)
            return cfg_dir / "config.json"
        return Path(sys.executable).resolve().parent / "config.json"
    return Path(__file__).resolve().parent / "config.json"


CONFIG_PATH = get_config_path()


@dataclass
class OverlaySettings:
    x: Optional[int] = None
    y: Optional[int] = None
    compact_mode: bool = False
    always_on_top: bool = True
    click_through: bool = False
    opacity: float = 0.92
    use_bits: bool = False  # False -> KB/s, MB/s; True -> Kbps, Mbps
    selected_interface: str = "AUTO"  # "AUTO", "ALL", or NIC name
    ping_host: str = "1.1.1.1"
    refresh_ms: int = 1000

    @classmethod
    def load(cls, path: Path = CONFIG_PATH) -> "OverlaySettings":
        if not path.exists():
            return cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return cls()
            valid_fields = {f.name for f in cls.__dataclass_fields__.values()}
            filtered = {k: v for k, v in data.items() if k in valid_fields}
            settings = cls(**filtered)
            settings.opacity = max(0.35, min(1.0, float(settings.opacity)))
            settings.refresh_ms = max(250, min(5000, int(settings.refresh_ms)))
            return settings
        except Exception:
            return cls()

    def save(self, path: Path = CONFIG_PATH) -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        except Exception:
            pass
