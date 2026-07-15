import argparse
import logging
import threading
import time
from datetime import datetime

import httpx
import uvicorn

from display_client.api_client import DisplayApiClient
from display_client.cache import MediaCache, MessageCache
from display_client.config import AppConfig, load_config
from display_client.regie_api import create_regie_app
from display_client.renderer import DisplayRenderer
from display_client.sanitization import sanitize_messages
from display_client.state import StateManager
from display_client.theme import load_theme
from display_client.types import DisplayMessage, DisplaySettings

LOGGER = logging.getLogger(__name__)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Paws on Stream display client")
    parser.add_argument("--dev-mode", action="store_true", help="Run in windowed mode")
    parser.add_argument("--poll-interval", type=int, default=None)
    parser.add_argument("--no-regie-api", action="store_true")
    return parser.parse_args()


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    args = parse_args()
    cfg = load_config()
    if args.poll_interval:
        cfg = _with_poll_interval(cfg, args.poll_interval)
    if args.no_regie_api:
        cfg = _with_regie_enabled(cfg, False)

    cache = MessageCache(cfg.cache_db_path)
    media_cache = MediaCache(cfg.media_cache_dir)
    state_manager = StateManager()

    api = DisplayApiClient(
        base_url=cfg.api_base_url,
        api_token=cfg.api_token,
        device_id=cfg.device_id,
        allowed_media_hosts=cfg.allowed_media_hosts,
    )
    settings = _safe_fetch_settings(api)
    theme = load_theme(
        settings.overlay_theme,
        cfg.theme_dir,
        font_size_override=settings.overlay_font_size,
    )
    renderer = DisplayRenderer(theme=theme, dev_mode=args.dev_mode)
    renderer.start()

    _load_cached_messages(cache, renderer)
    _register_device(api, cfg)

    server, server_thread = _start_regie_server(
        cfg=cfg,
        state_manager=state_manager,
        cache=cache,
        media_cache=media_cache,
        renderer=renderer,
    )

    try:
        _run_loop(
            cfg=cfg,
            api=api,
            cache=cache,
            renderer=renderer,
            state_manager=state_manager,
            settings=settings,
        )
    finally:
        if server:
            server.should_exit = True
        if server_thread:
            server_thread.join(timeout=3)
        renderer.stop()
        api.close()
    return 0


def _run_loop(
    *,
    cfg: AppConfig,
    api: DisplayApiClient,
    cache: MessageCache,
    renderer: DisplayRenderer,
    state_manager: StateManager,
    settings: DisplaySettings,
) -> None:
    since_cursor: datetime | None = None
    next_settings_refresh_at = time.time() + cfg.settings_refresh_sec
    last_mode = "running"

    while True:
        runtime = state_manager.snapshot()

        if last_mode != runtime.mode and runtime.mode == "running":
            cutoff = runtime.pause_timestamp or runtime.killswitch_timestamp
            if cutoff:
                since_cursor = cutoff
        last_mode = runtime.mode

        if runtime.mode == "killswitched":
            renderer.clear()
            time.sleep(0.2)
            continue

        if time.time() >= next_settings_refresh_at:
            settings = _safe_fetch_settings(api)
            theme = load_theme(
                settings.overlay_theme,
                cfg.theme_dir,
                font_size_override=settings.overlay_font_size,
            )
            renderer.set_theme(theme)
            next_settings_refresh_at = time.time() + cfg.settings_refresh_sec

        if runtime.mode == "paused":
            _ack_displayed(api, cache, renderer, settings)
            time.sleep(0.2)
            continue

        try:
            messages, poll_after = api.poll_messages(since=since_cursor)
            cache.upsert_messages(messages)
            renderer.enqueue_messages(messages)
            if messages:
                since_cursor = max(m.created_at for m in messages)
            _ack_displayed(api, cache, renderer, settings)
            time.sleep(max(1, poll_after))
        except (httpx.RequestError, httpx.HTTPStatusError) as exc:
            LOGGER.warning("Polling failed: %s", exc)
            _ack_displayed(api, cache, renderer, settings)
            time.sleep(max(1, cfg.poll_interval_sec))


def _ack_displayed(
    api: DisplayApiClient,
    cache: MessageCache,
    renderer: DisplayRenderer,
    settings: DisplaySettings,
) -> None:
    displayed_ids = renderer.update(
        duration_sec=settings.display_duration_sec,
        mode=settings.display_mode,
    )
    for message_id in displayed_ids:
        try:
            api.mark_displayed(message_id)
        except (httpx.RequestError, httpx.HTTPStatusError):
            LOGGER.warning("Failed to report displayed message id=%s", message_id)
        cache.mark_displayed(message_id)


def _start_regie_server(
    *,
    cfg: AppConfig,
    state_manager: StateManager,
    cache: MessageCache,
    media_cache: MediaCache,
    renderer: DisplayRenderer,
) -> tuple[uvicorn.Server | None, threading.Thread | None]:
    if not cfg.regie_enabled:
        return None, None

    def on_clear() -> None:
        cache.clear_messages()
        media_cache.clear()
        renderer.clear()

    app = create_regie_app(
        state_manager=state_manager,
        killswitch_token=cfg.killswitch_token,
        on_clear=on_clear,
    )
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host=cfg.regie_host,
            port=cfg.regie_port,
            log_level="warning",
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    return server, thread


def _safe_fetch_settings(api: DisplayApiClient) -> DisplaySettings:
    try:
        return api.fetch_settings()
    except (httpx.RequestError, httpx.HTTPStatusError) as exc:
        LOGGER.warning("Falling back to default settings: %s", exc)
        return DisplaySettings()


def _load_cached_messages(cache: MessageCache, renderer: DisplayRenderer) -> None:
    raw = cache.get_recent(limit=10)
    parsed: list[DisplayMessage] = sanitize_messages(raw)
    if parsed:
        renderer.enqueue_messages(parsed)


def _register_device(api: DisplayApiClient, cfg: AppConfig) -> None:
    try:
        api.register_device(
            hostname=cfg.hostname,
            location=cfg.location,
            is_active=True,
        )
    except (httpx.RequestError, httpx.HTTPStatusError) as exc:
        LOGGER.warning("Unable to register device: %s", exc)


def _with_poll_interval(cfg: AppConfig, poll_interval_sec: int) -> AppConfig:
    return AppConfig(
        api_base_url=cfg.api_base_url,
        api_token=cfg.api_token,
        device_id=cfg.device_id,
        hostname=cfg.hostname,
        location=cfg.location,
        poll_interval_sec=max(1, poll_interval_sec),
        settings_refresh_sec=cfg.settings_refresh_sec,
        cache_db_path=cfg.cache_db_path,
        media_cache_dir=cfg.media_cache_dir,
        regie_enabled=cfg.regie_enabled,
        regie_host=cfg.regie_host,
        regie_port=cfg.regie_port,
        killswitch_token=cfg.killswitch_token,
        theme_dir=cfg.theme_dir,
        allowed_media_hosts=cfg.allowed_media_hosts,
    )


def _with_regie_enabled(cfg: AppConfig, enabled: bool) -> AppConfig:
    return AppConfig(
        api_base_url=cfg.api_base_url,
        api_token=cfg.api_token,
        device_id=cfg.device_id,
        hostname=cfg.hostname,
        location=cfg.location,
        poll_interval_sec=cfg.poll_interval_sec,
        settings_refresh_sec=cfg.settings_refresh_sec,
        cache_db_path=cfg.cache_db_path,
        media_cache_dir=cfg.media_cache_dir,
        regie_enabled=enabled,
        regie_host=cfg.regie_host,
        regie_port=cfg.regie_port,
        killswitch_token=cfg.killswitch_token,
        theme_dir=cfg.theme_dir,
        allowed_media_hosts=cfg.allowed_media_hosts,
    )


if __name__ == "__main__":
    raise SystemExit(main())
