from datetime import UTC, datetime

import httpx

from display_client.api_client import DisplayApiClient


def _transport(handler):
    return httpx.MockTransport(handler)


def test_poll_messages_uses_results_shape():
    def handler(request: httpx.Request):
        if request.url.path.endswith("/messages/display/"):
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": "1",
                            "display_name": "Fox",
                            "content": "hello",
                            "media_type": "text",
                            "created_at": "2026-07-15T12:00:00Z",
                        }
                    ]
                },
            )
        return httpx.Response(200, json={})

    client = DisplayApiClient(
        base_url="http://api",
        api_token="token",
        device_id="pi-01",
        client=httpx.Client(transport=_transport(handler)),
    )
    messages, poll_after = client.poll_messages(
        since=datetime(2026, 7, 15, tzinfo=UTC),
        limit=20,
    )
    assert len(messages) == 1
    assert messages[0].message_id == "1"
    assert poll_after == 3
    client.close()


def test_fetch_settings_defaults_missing_fields():
    def handler(request: httpx.Request):
        return httpx.Response(200, json={"overlay_theme": "east-default"})

    client = DisplayApiClient(
        base_url="http://api",
        api_token="token",
        device_id="pi-01",
        client=httpx.Client(transport=_transport(handler)),
    )
    settings = client.fetch_settings()
    assert settings.overlay_theme == "east-default"
    assert settings.display_duration_sec == 8
    client.close()
