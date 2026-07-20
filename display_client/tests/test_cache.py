from datetime import UTC, datetime, timedelta

from display_client.cache import MessageCache
from display_client.models import DisplayMessage


def _msg(i: int) -> DisplayMessage:
    return DisplayMessage(
        message_id=str(i),
        display_name=f"user-{i}",
        content=f"content-{i}",
        media_type="text",
        media_url="",
        sticker_emoji="",
        created_at=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=i),
    )


def test_cache_upsert_and_trim(tmp_path):
    cache = MessageCache(tmp_path / "messages.db", max_items=2)
    cache.upsert_messages([_msg(1), _msg(2), _msg(3)])
    recent = cache.get_recent(limit=10)
    assert len(recent) == 2
    assert {item["id"] for item in recent} == {"2", "3"}


def test_cache_mark_displayed(tmp_path):
    cache = MessageCache(tmp_path / "messages.db")
    cache.upsert_messages([_msg(1)])
    cache.mark_displayed("1")
    recent = cache.get_recent(limit=1)
    assert recent[0]["displayed"] is True


def test_cache_state_roundtrip(tmp_path):
    cache = MessageCache(tmp_path / "messages.db")
    cache.set_state("pause_timestamp", "2026-07-15T12:00:00Z")
    assert cache.get_state("pause_timestamp") == "2026-07-15T12:00:00Z"


def test_pending_display_ack_survives_until_marked_displayed(tmp_path):
    cache = MessageCache(tmp_path / "messages.db")
    cache.upsert_messages([_msg(1)])
    cache.queue_display_ack("1", 8)

    reopened = MessageCache(tmp_path / "messages.db")
    assert reopened.get_pending_display_acks() == [("1", 8)]

    reopened.mark_displayed("1")
    assert reopened.get_pending_display_acks() == []
