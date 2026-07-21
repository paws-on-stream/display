import socket
from dataclasses import dataclass
from pathlib import Path

from decouple import config


@dataclass(slots=True)
class AppConfig:
    api_base_url: str
    api_token: str
    device_id: str
    hostname: str
    location: str
    poll_interval_sec: int
    settings_refresh_sec: int
    cache_db_path: Path
    media_cache_dir: Path
    regie_enabled: bool
    regie_host: str
    regie_port: int
    killswitch_token: str
    theme_dir: Path
    theme_cache_dir: Path
    allowed_theme_hosts: tuple[str, ...]
    render_fps: int
    allowed_media_hosts: tuple[str, ...]
    display_index: int
    luma_display_index: int
    luma_mode: bool


def load_config() -> AppConfig:
    host = socket.gethostname()
    return AppConfig(
        api_base_url=config("API_BASE_URL", default="http://localhost:8000"),
        api_token=config("API_DISPLAY_TOKEN", default=""),
        device_id=config("DISPLAY_DEVICE_ID", default=f"pi-{host}"),
        hostname=config("DISPLAY_HOSTNAME", default=host),
        location=config("DISPLAY_LOCATION", default=""),
        poll_interval_sec=config("POLL_INTERVAL_SEC", cast=int, default=3),
        settings_refresh_sec=config("SETTINGS_REFRESH_SEC", cast=int, default=15),
        cache_db_path=Path(config("CACHE_DB_PATH", default="messages_cache.db")),
        media_cache_dir=Path(config("MEDIA_CACHE_DIR", default="./media-cache")),
        regie_enabled=config("REGIE_API_ENABLED", cast=bool, default=True),
        regie_host=config("REGIE_API_HOST", default="0.0.0.0"),
        regie_port=config("REGIE_API_PORT", cast=int, default=8765),
        killswitch_token=config("KILLSWITCH_TOKEN", default="change-me"),
        theme_dir=Path(config("THEME_DIR", default="./display_client/assets/themes")),
        theme_cache_dir=Path(config("THEME_CACHE_DIR", default="./theme-cache")),
        allowed_theme_hosts=_parse_hosts(config("ALLOWED_THEME_HOSTS", default="")),
        render_fps=max(1, min(240, config("RENDER_FPS", cast=int, default=50))),
        allowed_media_hosts=_parse_hosts(config("ALLOWED_MEDIA_HOSTS", default="")),
        display_index=config("DISPLAY_INDEX", cast=int, default=0),
        luma_display_index=config("LUMA_DISPLAY_INDEX", cast=int, default=1),
        luma_mode=config("LUMA_MODE", cast=bool, default=True),
    )


def _parse_hosts(raw: str) -> tuple[str, ...]:
    if not raw.strip():
        return ()
    return tuple(h.strip() for h in raw.split(",") if h.strip())
