import sys
from datetime import UTC, datetime

from display_client.cache import MessageCache
from display_client.main import _load_poll_cursor, _save_poll_cursor, parse_args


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
