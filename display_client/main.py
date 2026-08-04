import argparse
import json
import logging
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime
from urllib.parse import urlparse

import httpx
import uvicorn

from display_client.api_client import DisplayApiClient
from display_client.cache import MediaCache, MessageCache
from display_client.config import AppConfig, load_config
from display_client.models import DisplayMessage, DisplaySettings
from display_client.regie_api import create_regie_app
from display_client.renderer import DisplayRenderer
from display_client.sanitization import sanitize_messages
from display_client.state import StateManager
from display_client.theme_manager import ThemePackageManager

LOGGER = logging.getLogger(__name__)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Paws on Stream display client")
    parser.add_argument("--dev-mode", action="store_true", help="Run in windowed mode")
    parser.add_argument("--poll-interval", type=int, default=None)
    parser.add_argument("--no-regie-api", action="store_true")
    luma_group = parser.add_mutually_exclusive_group()
    luma_group.add_argument(
        "--luma-mode",
        dest="luma_mode",
        action="store_true",
        help="Enable the synchronized luma output",
    )
    luma_group.add_argument(
        "--no-luma-mode",
        dest="luma_mode",
        action="store_false",
        help="Disable the synchronized luma output",
    )
    parser.set_defaults(luma_mode=None)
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
    if args.luma_mode is not None:
        cfg = _with_luma_mode(cfg, args.luma_mode)

    cache = MessageCache(cfg.cache_db_path)
    media_cache = MediaCache(cfg.media_cache_dir)
    state_manager = StateManager()

    api = DisplayApiClient(
        base_url=cfg.api_base_url,
        api_token=cfg.api_token,
        device_id=cfg.device_id,
        allowed_media_hosts=cfg.allowed_media_hosts,
    )
    settings = _safe_fetch_settings(api, cache=cache)
    theme_manager = ThemePackageManager(
        local_theme_dir=cfg.theme_dir,
        cache_dir=cfg.theme_cache_dir,
        allowed_hosts=_theme_hosts(cfg),
        request_headers=api.authentication_headers,
    )
    theme = _resolve_theme(theme_manager, settings)
    renderer = DisplayRenderer(
        theme=theme,
        dev_mode=args.dev_mode,
        display_index=cfg.display_index,
        luma_display_index=cfg.luma_display_index,
        luma_mode=cfg.luma_mode,
        media_cache_dir=cfg.media_cache_dir,
        allowed_media_hosts=cfg.allowed_media_hosts,
        render_fps=cfg.render_fps,
    )
    renderer.start()
    if not renderer.has_text_backend():
        LOGGER.error(
            "No usable pygame text backend found. "
            "Use Python 3.12/3.13 and recreate the Poetry environment."
        )
        renderer.stop()
        theme_manager.close()
        api.close()
        return 1

    _load_cached_messages(
        cache,
        renderer,
        max_age_sec=settings.display_duration_sec,
    )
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
            theme_manager=theme_manager,
        )
    finally:
        if server:
            server.should_exit = True
        if server_thread:
            server_thread.join(timeout=3)
        renderer.stop()
        theme_manager.close()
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
    theme_manager: ThemePackageManager,
) -> None:
    since_cursor, after_id = _load_poll_cursor(cache)
    now = time.time()
    next_settings_refresh_at = now + cfg.settings_refresh_sec
    next_poll_at = now
    last_mode = "running"
    locally_displayed_ids: set[str] = set()
    network_failures = 0
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="display-network")
    poll_future: Future | None = None
    settings_future: Future | None = None
    feedback_future: Future | None = None
    next_feedback_at = now
    executor.submit(_register_device, api, cfg, settings)

    try:
        while True:
            now = time.time()
            renderer.process_events()
            if renderer.close_requested():
                LOGGER.info("Display window closed; shutting down")
                break
            runtime = state_manager.snapshot()

            if state_manager.consume_clear_request():
                renderer.clear()
            if state_manager.consume_skip_request():
                if _skip_current_message(renderer, cache, mode=settings.display_mode):
                    # Do not leave an empty display waiting for the regular poll
                    # interval.  A queued message is rendered on this tick; if the
                    # local queue is exhausted, fetch its successor immediately.
                    next_poll_at = now

            if last_mode != runtime.mode and runtime.mode == "running":
                cutoff = runtime.pause_timestamp or runtime.killswitch_timestamp
                if cutoff:
                    since_cursor = cutoff
                    after_id = None
                    _save_poll_cursor(cache, since_cursor, after_id)
                next_poll_at = now
            last_mode = runtime.mode

            if settings_future is not None and settings_future.done():
                previous_settings = settings
                settings, theme = settings_future.result()
                if _theme_package_changed(previous_settings, settings):
                    if (
                        settings.theme_reload_generation
                        != previous_settings.theme_reload_generation
                    ):
                        theme_manager.invalidate(
                            settings.overlay_theme, settings.overlay_theme_version
                        )
                        theme = _resolve_theme(theme_manager, settings)
                    renderer.set_theme(theme)
                executor.submit(_register_device, api, cfg, settings)
                settings_future = None

            if poll_future is not None and poll_future.done():
                try:
                    messages, poll_after = poll_future.result()
                except httpx.HTTPStatusError as exc:
                    LOGGER.warning("Polling failed: %s", exc)
                    delay = _compute_retry_delay(
                        exc,
                        fallback=cfg.poll_interval_sec,
                    )
                    next_poll_at = now + delay
                except httpx.RequestError as exc:
                    LOGGER.warning("Polling failed: %s", exc)
                    network_failures += 1
                    delay = min(
                        60,
                        max(1, cfg.poll_interval_sec) * (2 ** min(network_failures, 5)),
                    )
                    next_poll_at = now + delay
                else:
                    fetched_messages = messages
                    messages = [
                        message
                        for message in fetched_messages
                        if message.message_id not in locally_displayed_ids
                    ]
                    cache.upsert_messages(messages)
                    renderer.enqueue_messages(messages)
                    if fetched_messages:
                        since_cursor = fetched_messages[-1].created_at
                        after_id = fetched_messages[-1].message_id
                        _save_poll_cursor(cache, since_cursor, after_id)
                    network_failures = 0
                    next_poll_at = now + max(1, poll_after)
                poll_future = None

            if feedback_future is not None and feedback_future.done():
                try:
                    locally_displayed_ids.update(feedback_future.result())
                except Exception:
                    LOGGER.exception("Unexpected feedback worker failure")
                feedback_future = None
                next_feedback_at = now + 0.5

            displayed_entries = renderer.update(
                duration_sec=settings.display_duration_sec,
                mode=settings.display_mode,
                scroll_speed_px=settings.scroll_speed_px,
            )
            for message_id, duration_actual in displayed_entries:
                cache.queue_display_ack(message_id, duration_actual)

            if runtime.mode == "killswitched":
                renderer.clear()
            else:
                if now >= next_settings_refresh_at and settings_future is None:
                    settings_future = executor.submit(
                        _fetch_settings_and_theme,
                        api,
                        theme_manager,
                        cache=cache,
                        fallback=settings,
                    )
                    next_settings_refresh_at = now + cfg.settings_refresh_sec
                if (
                    runtime.mode == "running"
                    and now >= next_poll_at
                    and poll_future is None
                ):
                    poll_future = executor.submit(
                        api.poll_messages,
                        since=since_cursor,
                        after_id=after_id,
                    )

            if feedback_future is None and now >= next_feedback_at:
                feedback_future = executor.submit(_flush_network_feedback, api, cache)
            time.sleep(1 / cfg.render_fps)
    finally:
        executor.shutdown(wait=False, cancel_futures=True)


def _skip_current_message(
    renderer: DisplayRenderer,
    cache: MessageCache,
    *,
    mode: str,
) -> bool:
    """Discard the visible entry and queue its zero-duration display ACK."""
    skipped = renderer.skip_current(mode=mode)
    if skipped is None:
        LOGGER.info("Skip requested, but no message is currently displayed")
        return False
    cache.queue_display_ack(*skipped)
    LOGGER.info("Skipped current message id=%s; polling for a successor", skipped[0])
    return True


def _flush_network_feedback(
    api: DisplayApiClient,
    cache: MessageCache,
) -> list[str]:
    displayed_ids: list[str] = []
    for message_id, duration_actual in cache.get_pending_display_acks():
        try:
            api.mark_displayed(message_id, display_duration_actual=duration_actual)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                LOGGER.info(
                    "Displayed message no longer exists upstream; "
                    "completing local ack id=%s",
                    message_id,
                )
                cache.mark_displayed(message_id)
                displayed_ids.append(message_id)
                continue
            LOGGER.warning("Failed to report displayed message id=%s", message_id)
            cache.record_display_ack_failure(message_id)
            continue
        except httpx.RequestError:
            LOGGER.warning("Failed to report displayed message id=%s", message_id)
            cache.record_display_ack_failure(message_id)
            continue
        cache.mark_displayed(message_id)
        displayed_ids.append(message_id)
    _flush_pending_events(api, cache)
    return displayed_ids


def _compute_retry_delay(exc: httpx.HTTPStatusError, *, fallback: int) -> int:
    response = exc.response
    retry_after = response.headers.get("Retry-After")
    if retry_after and retry_after.isdigit():
        return max(1, int(retry_after))
    if response.status_code == 429:
        return max(5, fallback)
    return max(1, fallback)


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

    def on_killswitch() -> None:
        timestamp = state_manager.snapshot().killswitch_timestamp
        if timestamp:
            cache.set_state("killswitch_timestamp", timestamp.isoformat())
            cache.queue_event("killswitch_activated", timestamp.isoformat())

    app = create_regie_app(
        state_manager=state_manager,
        killswitch_token=cfg.killswitch_token,
        on_clear=on_clear,
        on_killswitch=on_killswitch,
        health_provider=lambda: {
            "mode": state_manager.snapshot().mode,
            "renderer_ready": renderer.has_text_backend(),
            "pending_acks": len(cache.get_pending_display_acks(limit=1000)),
            "theme": renderer.theme.name,
            "outputs": renderer.output_count(),
        },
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


def _flush_pending_events(api: DisplayApiClient, cache: MessageCache) -> None:
    for event_id, event_type, occurred_at in cache.get_pending_events():
        try:
            api.report_display_event(event_type, occurred_at=occurred_at)
        except (httpx.RequestError, httpx.HTTPStatusError):
            cache.record_event_failure(event_id)
            continue
        cache.mark_event_sent(event_id)


def _safe_fetch_settings(
    api: DisplayApiClient,
    *,
    cache: MessageCache | None = None,
    fallback: DisplaySettings | None = None,
) -> DisplaySettings:
    try:
        settings = api.fetch_settings()
        if cache is not None:
            cache.set_state(
                "display_settings",
                json.dumps(
                    {
                        "overlay_theme": settings.overlay_theme,
                        "overlay_font_size": settings.overlay_font_size,
                        "display_duration_sec": settings.display_duration_sec,
                        "display_mode": settings.display_mode,
                        "scroll_speed_px": settings.scroll_speed_px,
                        "overlay_theme_version": settings.overlay_theme_version,
                        "overlay_theme_manifest_url": (
                            settings.overlay_theme_manifest_url
                        ),
                        "theme_reload_generation": settings.theme_reload_generation,
                    }
                ),
            )
        return settings
    except (httpx.RequestError, httpx.HTTPStatusError, TypeError, ValueError) as exc:
        LOGGER.warning("Unable to refresh settings; keeping last valid values: %s", exc)
        if fallback is not None:
            return fallback
        if cache is not None:
            raw = cache.get_state("display_settings")
            if raw:
                try:
                    return DisplaySettings(**json.loads(raw))
                except (TypeError, ValueError, json.JSONDecodeError):
                    LOGGER.warning("Ignoring invalid cached display settings")
        return DisplaySettings()


def _resolve_theme(manager: ThemePackageManager, settings: DisplaySettings):
    return manager.resolve(
        theme_id=settings.overlay_theme,
        version=settings.overlay_theme_version,
        manifest_url=settings.overlay_theme_manifest_url,
        font_size_override=settings.overlay_font_size,
    )


def _theme_package_changed(
    previous: DisplaySettings,
    current: DisplaySettings,
) -> bool:
    """Return whether the source package or an explicit reload changed."""
    return (
        previous.overlay_theme,
        previous.overlay_theme_version,
        previous.overlay_theme_manifest_url,
        previous.theme_reload_generation,
    ) != (
        current.overlay_theme,
        current.overlay_theme_version,
        current.overlay_theme_manifest_url,
        current.theme_reload_generation,
    )


def _theme_hosts(cfg: AppConfig) -> tuple[str, ...]:
    api_host = urlparse(cfg.api_base_url).hostname
    return tuple(
        dict.fromkeys((*cfg.allowed_theme_hosts, *((api_host,) if api_host else ())))
    )


def _fetch_settings_and_theme(
    api: DisplayApiClient,
    manager: ThemePackageManager,
    *,
    cache: MessageCache | None = None,
    fallback: DisplaySettings | None = None,
):
    settings = _safe_fetch_settings(api, cache=cache, fallback=fallback)
    return settings, _resolve_theme(manager, settings)


def _load_cached_messages(
    cache: MessageCache,
    renderer: DisplayRenderer,
    *,
    max_age_sec: int,
) -> None:
    raw = cache.get_recent(limit=10)
    raw = [item for item in raw if not item.get("displayed", False)]
    parsed: list[DisplayMessage] = sanitize_messages(raw)
    cutoff = datetime.now(tz=parsed[0].created_at.tzinfo) if parsed else None
    if cutoff is not None:
        parsed = [
            message
            for message in parsed
            if (cutoff - message.created_at).total_seconds() <= max(0, max_age_sec)
        ]
    if parsed:
        renderer.enqueue_messages(parsed)


def _parse_cached_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed


def _load_poll_cursor(cache: MessageCache) -> tuple[datetime | None, str | None]:
    raw = cache.get_state("poll_cursor")
    if raw:
        try:
            cursor = json.loads(raw)
        except json.JSONDecodeError:
            LOGGER.warning("Ignoring invalid persisted poll cursor")
        else:
            if isinstance(cursor, dict):
                created_at = _parse_cached_datetime(cursor.get("created_at"))
                message_id = str(cursor.get("message_id") or "").strip() or None
                if created_at and message_id:
                    return created_at, message_id
            LOGGER.warning("Ignoring incomplete persisted poll cursor")

    # Migration from the timestamp-only cursor used by older releases.
    return _parse_cached_datetime(cache.get_state("since_cursor")), None


def _save_poll_cursor(
    cache: MessageCache,
    created_at: datetime | None,
    message_id: str | None,
) -> None:
    if created_at is None:
        return
    cache.set_state(
        "poll_cursor",
        json.dumps(
            {"created_at": created_at.isoformat(), "message_id": message_id or ""}
        ),
    )


def _register_device(
    api: DisplayApiClient, cfg: AppConfig, settings: DisplaySettings
) -> None:
    try:
        api.register_device(
            hostname=cfg.hostname,
            location=cfg.location,
            is_active=True,
            theme_cache_theme=settings.overlay_theme,
            theme_cache_version=settings.overlay_theme_version,
            theme_reload_generation=settings.theme_reload_generation,
        )
    except (httpx.RequestError, httpx.HTTPStatusError) as exc:
        LOGGER.warning("Unable to register device: %s", exc)


def _with_poll_interval(cfg: AppConfig, poll_interval_sec: int) -> AppConfig:
    return replace(cfg, poll_interval_sec=max(1, poll_interval_sec))


def _with_regie_enabled(cfg: AppConfig, enabled: bool) -> AppConfig:
    return replace(cfg, regie_enabled=enabled)


def _with_luma_mode(cfg: AppConfig, enabled: bool) -> AppConfig:
    return replace(cfg, luma_mode=enabled)


if __name__ == "__main__":
    raise SystemExit(main())
