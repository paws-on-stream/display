import pytest

from display_client.sanitization import (
    sanitize_media_url,
    sanitize_message_payload,
    sanitize_text,
)


def test_sanitize_text_removes_control_chars_and_truncates():
    raw = "Hello\u200b\x00 World"
    cleaned = sanitize_text(raw, max_len=5)
    assert cleaned == "Hello"


def test_sanitize_media_url_only_http_https():
    assert sanitize_media_url("javascript:alert(1)", allowed_hosts=()) == ""
    assert sanitize_media_url("http://example.com/a.png", allowed_hosts=()) == ""
    assert sanitize_media_url(
        "http://example.com/a.webp", allowed_hosts=("example.com",)
    ) == ("http://example.com/a.webp")


def test_sanitize_message_payload_rejects_missing_id():
    payload = {"content": "hello", "created_at": "2026-07-15T12:00:00Z"}
    assert sanitize_message_payload(payload) is None


def test_sanitize_message_payload_accepts_valid_message():
    payload = {
        "id": 123,
        "display_name": "Fox",
        "content": "Hi there",
        "media_type": "text",
        "created_at": "2026-07-15T12:00:00Z",
    }
    msg = sanitize_message_payload(payload)
    assert msg is not None
    assert msg.message_id == "123"
    assert msg.display_name == "Fox"
    assert msg.content == "Hi there"


def test_sanitize_message_payload_uses_nested_participant_display_name():
    payload = {
        "id": "abc-123",
        "participant": {"display_name": "NestedFox"},
        "content": "Hello",
        "media_type": "text",
        "created_at": "2026-07-15T12:00:00Z",
    }
    msg = sanitize_message_payload(payload)
    assert msg is not None
    assert msg.display_name == "NestedFox"


@pytest.mark.parametrize("media_type", ["photo", "gif"])
def test_sanitize_rejects_media_without_allowed_webp_url(media_type):
    payload = {
        "id": "media-1",
        "display_name": "Fox",
        "content": "",
        "media_type": media_type,
        "media_url": "https://blocked.example/media.webp",
        "created_at": "2026-07-15T12:00:00Z",
    }

    assert sanitize_message_payload(payload, allowed_media_hosts=()) is None


def test_sanitize_rejects_sticker_without_media_or_emoji():
    payload = {
        "id": "sticker-1",
        "display_name": "Fox",
        "content": "",
        "media_type": "sticker",
        "created_at": "2026-07-15T12:00:00Z",
    }

    assert sanitize_message_payload(payload) is None


def test_sanitize_allows_sticker_emoji_fallback():
    payload = {
        "id": "sticker-2",
        "display_name": "Fox",
        "content": "",
        "media_type": "sticker",
        "sticker_emoji": "🐾",
        "created_at": "2026-07-15T12:00:00Z",
    }

    message = sanitize_message_payload(payload)

    assert message is not None
    assert message.sticker_emoji == "🐾"
