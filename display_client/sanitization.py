import logging
import unicodedata
from datetime import UTC, datetime
from urllib.parse import urlparse

from display_client.models import DisplayMessage

LOGGER = logging.getLogger(__name__)
ALLOWED_MEDIA_TYPES = {"text", "photo", "gif", "sticker"}


def sanitize_messages(
    payloads: list[dict],
    *,
    max_content_length: int = 4096,
    allowed_media_hosts: tuple[str, ...] = (),
) -> list[DisplayMessage]:
    cleaned: list[DisplayMessage] = []
    for payload in payloads:
        message = sanitize_message_payload(
            payload,
            max_content_length=max_content_length,
            allowed_media_hosts=allowed_media_hosts,
        )
        if message:
            cleaned.append(message)
    return cleaned


def sanitize_message_payload(
    payload: dict,
    *,
    max_content_length: int = 4096,
    allowed_media_hosts: tuple[str, ...] = (),
) -> DisplayMessage | None:
    message_id = _normalize_message_id(payload.get("id"))
    if not message_id:
        LOGGER.warning("Rejected message without valid id")
        return None

    media_type = str(payload.get("media_type") or "text").strip().lower()
    if media_type not in ALLOWED_MEDIA_TYPES:
        media_type = "text"

    content = sanitize_text(payload.get("content", ""), max_len=max_content_length)
    if media_type == "text" and not content:
        LOGGER.warning("Rejected empty text message id=%s", message_id)
        return None

    created_at = _parse_datetime(payload.get("created_at"))
    if not created_at:
        LOGGER.warning("Rejected message with invalid created_at id=%s", message_id)
        return None

    media_url = sanitize_media_url(
        payload.get("media_url", ""),
        allowed_hosts=allowed_media_hosts,
    )

    display_name = sanitize_text(_extract_display_name(payload), max_len=64)
    if not display_name:
        display_name = "Anonymous"

    sticker_emoji = sanitize_text(payload.get("sticker_emoji", ""), max_len=16)
    if media_type in {"photo", "gif"} and not media_url:
        LOGGER.warning(
            "Rejected %s message without valid WebP URL id=%s",
            media_type,
            message_id,
        )
        return None
    if media_type == "sticker" and not media_url and not sticker_emoji:
        LOGGER.warning("Rejected sticker without media or emoji id=%s", message_id)
        return None

    return DisplayMessage(
        message_id=message_id,
        display_name=display_name,
        content=content,
        media_type=media_type,
        media_url=media_url,
        sticker_emoji=sticker_emoji,
        created_at=created_at,
    )


def sanitize_text(value: object, *, max_len: int) -> str:
    text = str(value or "")
    text = unicodedata.normalize("NFKC", text)
    text = "".join(ch for ch in text if _is_allowed_char(ch))
    text = text.strip()
    if len(text) > max_len:
        text = text[:max_len]
    return text


def sanitize_media_url(url: object, *, allowed_hosts: tuple[str, ...]) -> str:
    if not url:
        return ""
    parsed = urlparse(str(url).strip())
    if parsed.scheme not in {"http", "https"}:
        return ""
    if not parsed.netloc:
        return ""
    if not allowed_hosts or parsed.hostname not in set(allowed_hosts):
        return ""
    return parsed.geturl()


def _normalize_message_id(value: object) -> str:
    if value is None:
        return ""
    msg_id = str(value).strip()
    return msg_id[:80]


def _parse_datetime(value: object) -> datetime | None:
    if not value:
        return None
    try:
        text = str(value).replace("Z", "+00:00")
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _is_allowed_char(ch: str) -> bool:
    if ch in {"\n", "\t"}:
        return True
    category = unicodedata.category(ch)
    return category not in {"Cc", "Cf"}


def _extract_display_name(payload: dict) -> str:
    direct = payload.get("display_name")
    if direct:
        return str(direct)

    participant = payload.get("participant")
    if isinstance(participant, dict):
        nested = participant.get("display_name")
        if nested:
            return str(nested)

    return "Anonymous"
