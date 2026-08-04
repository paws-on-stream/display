import json
from datetime import UTC, datetime

import httpx
import pytest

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


def test_poll_messages_sends_composite_cursor():
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request):
        requests.append(request)
        return httpx.Response(200, json={"results": []})

    client = DisplayApiClient(
        base_url="http://api",
        api_token="token",
        device_id="pi-01",
        client=httpx.Client(transport=_transport(handler)),
    )
    client.poll_messages(
        since=datetime(2026, 7, 15, tzinfo=UTC),
        after_id="e954172f-5dfe-4c71-9a11-4c0d0de6eb32",
    )
    assert requests[0].url.params["after_id"] == "e954172f-5dfe-4c71-9a11-4c0d0de6eb32"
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


def test_fetch_settings_accepts_nested_theme_package():
    def handler(request: httpx.Request):
        return httpx.Response(
            200,
            json={
                "overlay_theme": "east13",
                "overlay_theme_package": {
                    "version": "3.0.0",
                    "manifest_url": "https://themes.example/theme.json",
                },
            },
        )

    client = DisplayApiClient(
        base_url="http://api",
        api_token="token",
        device_id="pi-01",
        client=httpx.Client(transport=_transport(handler)),
    )
    settings = client.fetch_settings()
    assert settings.overlay_theme_version == "3.0.0"
    assert settings.overlay_theme_manifest_url.endswith("theme.json")
    client.close()


def test_mark_displayed_identifies_each_display_in_header_and_payload():
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request):
        requests.append(request)
        return httpx.Response(200, json={})

    for device_id in ("pi-01", "pi-02"):
        client = DisplayApiClient(
            base_url="http://api",
            api_token="token",
            device_id=device_id,
            client=httpx.Client(transport=_transport(handler)),
        )
        client.mark_displayed("42", display_duration_actual=8)
        client.close()

    assert [request.headers["X-Device-ID"] for request in requests] == [
        "pi-01",
        "pi-02",
    ]
    assert [json.loads(request.content)["device_id"] for request in requests] == [
        "pi-01",
        "pi-02",
    ]


def test_register_device_keeps_404_as_an_error():
    client = DisplayApiClient(
        base_url="http://api",
        api_token="token",
        device_id="unknown-device",
        client=httpx.Client(
            transport=_transport(lambda request: httpx.Response(404, json={}))
        ),
    )

    try:
        with pytest.raises(httpx.HTTPStatusError):
            client.register_device(hostname="pi")
    finally:
        client.close()
