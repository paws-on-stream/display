import sys
from datetime import UTC, datetime

from display_client.cache import MessageCache
from display_client.main import (
    _load_poll_cursor,
    _save_poll_cursor,
    _skip_current_message,
    _theme_package_changed,
    parse_args,
)
from display_client.models import DisplaySettings


def test_parse_args_defaults_to_config(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["display-client"])
    args = parse_args()
    assert args.luma_mode is None


def test_parse_args_can_disable_luma(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["display-client", "--no-luma-mode"])
    args = parse_args()
    assert args.luma_mode is False


def test_parse_args_can_enable_luma(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["display-client", "--luma-mode"])
    args = parse_args()
    assert args.luma_mode is True


def test_poll_cursor_persists_message_id_and_migrates_timestamp_only_cache(tmp_path):
    cache = MessageCache(tmp_path / "messages.db")
    timestamp = datetime(2026, 7, 29, 12, 0, tzinfo=UTC)
    _save_poll_cursor(cache, timestamp, "message-42")
    assert _load_poll_cursor(MessageCache(tmp_path / "messages.db")) == (
        timestamp,
        "message-42",
    )

    legacy_cache = MessageCache(tmp_path / "legacy.db")
    legacy_cache.set_state("since_cursor", timestamp.isoformat())
    assert _load_poll_cursor(legacy_cache) == (timestamp, None)


def test_skip_queues_immediate_ack_for_the_removed_message():
    class Renderer:
        def skip_current(self, *, mode):
            assert mode == "chat"
            return ("message-42", 0)

    class Cache:
        def __init__(self):
            self.acks = []

        def queue_display_ack(self, message_id, duration_actual):
            self.acks.append((message_id, duration_actual))

    cache = Cache()

    assert _skip_current_message(Renderer(), cache, mode="chat") is True
    assert cache.acks == [("message-42", 0)]


def test_skip_without_visible_message_does_not_queue_ack():
    class Renderer:
        def skip_current(self, *, mode):
            return None

    class Cache:
        def queue_display_ack(self, message_id, duration_actual):
            raise AssertionError("an empty skip must not be acknowledged")

    assert _skip_current_message(Renderer(), Cache(), mode="chat") is False


def test_theme_package_change_detects_version_or_manifest_url():
    previous = DisplaySettings(
        overlay_theme="east13",
        overlay_theme_version="3.0.0",
        overlay_theme_manifest_url="https://themes.example/east13/",
        theme_reload_generation=3,
    )

    assert _theme_package_changed(
        previous,
        DisplaySettings(
            overlay_theme="east13",
            overlay_theme_version="3.0.1",
            overlay_theme_manifest_url="https://themes.example/east13/",
            theme_reload_generation=3,
        ),
    )
    assert _theme_package_changed(
        previous,
        DisplaySettings(
            overlay_theme="east13",
            overlay_theme_version="3.0.0",
            overlay_theme_manifest_url="https://themes.example/east13-next/",
            theme_reload_generation=3,
        ),
    )
    assert not _theme_package_changed(previous, previous)
