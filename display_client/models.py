from dataclasses import dataclass
from datetime import datetime


@dataclass(slots=True)
class DisplayMessage:
    message_id: str
    display_name: str
    content: str
    media_type: str
    media_url: str
    sticker_emoji: str
    created_at: datetime


@dataclass(slots=True)
class DisplaySettings:
    overlay_theme: str = "east-default"
    overlay_font_size: int = 24
    display_duration_sec: int = 8
    display_mode: str = "chat"
    scroll_speed_px: int = 3
    overlay_theme_version: str = ""
    overlay_theme_manifest_url: str = ""
    theme_reload_generation: int = 0
