from datetime import datetime

import httpx

from display_client.models import DisplayMessage, DisplaySettings
from display_client.sanitization import sanitize_messages


class DisplayApiClient:
    def __init__(
        self,
        *,
        base_url: str,
        api_token: str,
        device_id: str,
        allowed_media_hosts: tuple[str, ...] = (),
        timeout: float = 10.0,
        client: httpx.Client | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.api_token = api_token
        self.device_id = device_id
        self.allowed_media_hosts = allowed_media_hosts
        self.client = client or httpx.Client(timeout=timeout)

    def close(self) -> None:
        self.client.close()

    @property
    def _headers(self) -> dict[str, str]:
        return {
            "X-API-Token": self.api_token,
            "X-Device-ID": self.device_id,
        }

    @property
    def authentication_headers(self) -> dict[str, str]:
        return self._headers.copy()

    def register_device(
        self,
        *,
        hostname: str,
        location: str = "",
        is_active: bool = True,
        theme_cache_theme: str = "",
        theme_cache_version: str = "",
        theme_reload_generation: int = 0,
    ) -> dict:
        payload = {
            "device_id": self.device_id,
            "hostname": hostname,
            "location": location,
            "is_active": is_active,
            "theme_cache_theme": theme_cache_theme,
            "theme_cache_version": theme_cache_version,
            "theme_reload_generation": max(0, int(theme_reload_generation)),
        }
        resp = self.client.post(
            f"{self.base_url}/api/v1/devices/register/",
            headers=self._headers,
            json=payload,
        )
        resp.raise_for_status()
        return resp.json()

    def fetch_settings(self) -> DisplaySettings:
        resp = self.client.get(
            f"{self.base_url}/api/v1/settings/1/",
            headers=self._headers,
        )
        resp.raise_for_status()
        data = resp.json()
        package = data.get("overlay_theme_package", {})
        if not isinstance(package, dict):
            package = {}
        return DisplaySettings(
            overlay_theme=str(data.get("overlay_theme", "east-default")),
            overlay_font_size=int(data.get("overlay_font_size", 24)),
            display_duration_sec=int(data.get("display_duration_sec", 8)),
            display_mode=str(data.get("display_mode", "chat")),
            scroll_speed_px=int(data.get("scroll_speed_px", 3)),
            overlay_theme_version=str(
                package.get("version", data.get("overlay_theme_version", ""))
            ),
            overlay_theme_manifest_url=str(
                package.get("manifest_url", data.get("overlay_theme_manifest_url", ""))
            ),
            theme_reload_generation=max(0, int(data.get("theme_reload_generation", 0))),
        )

    def poll_messages(
        self,
        *,
        since: datetime | None,
        after_id: str | None = None,
        limit: int = 20,
    ) -> tuple[list[DisplayMessage], int]:
        params: dict[str, str | int] = {"limit": limit}
        if since:
            params["since"] = since.isoformat()
        if after_id:
            params["after_id"] = after_id
        resp = self.client.get(
            f"{self.base_url}/api/v1/messages/display/",
            headers=self._headers,
            params=params,
        )
        resp.raise_for_status()
        payload = resp.json()
        raw_messages = payload.get("messages", payload.get("results", []))
        poll_after = int(payload.get("next_poll_after_sec", 3))
        messages = sanitize_messages(
            list(raw_messages),
            allowed_media_hosts=self.allowed_media_hosts,
        )
        return messages, max(1, poll_after)

    def mark_displayed(self, message_id: str, *, display_duration_actual: int) -> None:
        payload = {
            "device_id": self.device_id,
            "display_duration_actual": max(0, int(display_duration_actual)),
        }
        resp = self.client.post(
            f"{self.base_url}/api/v1/messages/{message_id}/displayed/",
            headers=self._headers,
            json=payload,
        )
        resp.raise_for_status()

    def report_display_event(self, event_type: str, *, occurred_at: str) -> None:
        resp = self.client.post(
            f"{self.base_url}/api/v1/events/killswitch/",
            headers=self._headers,
            json={
                "device_id": self.device_id,
                "event_type": event_type,
                "occurred_at": occurred_at,
            },
        )
        resp.raise_for_status()
