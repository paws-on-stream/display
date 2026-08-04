"""Display-side contract coverage for media emitted by the web API."""

import json
from datetime import UTC, datetime

import httpx
import pytest

from display_client.api_client import DisplayApiClient
from display_client.cache import MessageCache
from display_client.main import _flush_network_feedback
from display_client.models import DisplayMessage

WEB_HOST = "paws-on-stream.lurky.cat"


def _transport(requests: list[httpx.Request], payload: dict) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path.endswith("/messages/display/"):
            return httpx.Response(200, json={"results": [payload]})
        if request.method == "POST" and request.url.path.endswith("/displayed/"):
            return httpx.Response(200, json={"status": "logged"})
        return httpx.Response(404, json={"detail": "not found"})

    return httpx.MockTransport(handler)


@pytest.mark.parametrize(
    ("media_type", "suffix"),
    [("photo", "static.webp"), ("gif", "animated.webp")],
)
def test_web_media_payload_is_displayed_and_acknowledged(
    tmp_path, media_type: str, suffix: str
):
    """Accept the actual web display payload and send a device-scoped ack.

    The web suite covers Bot -> upload -> moderation -> display payload.  This
    mock transport covers the remaining API -> Display -> displayed callback
    boundary for both static and animated WebP assets.
    """
    payload = {
        "id": "42",
        "participant": {"display_name": "Foxy"},
        "content": "",
        "media_type": media_type,
        "media_url": f"https://{WEB_HOST}/media/media_assets/2026/07/{suffix}",
        "media_format": "webp",
        "media_animated": media_type == "gif",
        "media_sha256": "a" * 64,
        "sticker_emoji": "",
        "created_at": "2026-07-29T12:00:00Z",
    }
    requests: list[httpx.Request] = []
    client = DisplayApiClient(
        base_url=f"https://{WEB_HOST}",
        api_token="display-token",
        device_id="pi-media-contract",
        allowed_media_hosts=(WEB_HOST,),
        client=httpx.Client(transport=_transport(requests, payload)),
    )
    try:
        messages, poll_after = client.poll_messages(
            since=datetime(2026, 7, 29, tzinfo=UTC), limit=20
        )
        assert poll_after == 3
        assert len(messages) == 1
        assert messages[0].message_id == "42"
        assert messages[0].display_name == "Foxy"
        assert messages[0].media_type == media_type
        assert messages[0].media_url == payload["media_url"]

        cache = MessageCache(tmp_path / "messages.db")
        cache.upsert_messages(messages)
        cache.queue_display_ack(messages[0].message_id, 8)
        assert _flush_network_feedback(client, cache) == ["42"]
        assert cache.get_pending_display_acks() == []
    finally:
        client.close()

    ack = requests[-1]
    assert ack.headers["X-API-Token"] == "display-token"
    assert ack.headers["X-Device-ID"] == "pi-media-contract"
    assert json.loads(ack.content) == {
        "device_id": "pi-media-contract",
        "display_duration_actual": 8,
    }


def test_missing_displayed_message_is_completed_without_retry(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/messages/42/displayed/")
        return httpx.Response(404, json={"detail": "not found"})

    client = DisplayApiClient(
        base_url=f"https://{WEB_HOST}",
        api_token="display-token",
        device_id="pi-media-contract",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    cache = MessageCache(tmp_path / "messages.db")
    cache.upsert_messages(
        [
            DisplayMessage(
                message_id="42",
                display_name="Foxy",
                content="Hello",
                media_type="text",
                media_url="",
                sticker_emoji="",
                created_at=datetime(2026, 7, 29, tzinfo=UTC),
            )
        ]
    )
    cache.queue_display_ack("42", 8)

    try:
        assert _flush_network_feedback(client, cache) == ["42"]
    finally:
        client.close()

    assert cache.get_pending_display_acks() == []
    assert cache.get_recent(limit=1)[0]["displayed"] is True
