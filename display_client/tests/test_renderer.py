from datetime import UTC, datetime, timedelta

from display_client.renderer import DisplayRenderer
from display_client.theme import Theme
from display_client.types import DisplayMessage


def _theme() -> Theme:
    return Theme(
        name="east-default",
        background_color=(0, 0, 0),
        bubble_color=(16, 16, 16),
        text_color=(255, 255, 255),
        accent_color=(255, 0, 0),
        ticker_color=(32, 32, 32),
        font_name="freesansbold.ttf",
        font_size=24,
    )


def _message(message_id: str, seconds_ago: int = 0) -> DisplayMessage:
    return DisplayMessage(
        message_id=message_id,
        display_name="Fox",
        content="Hello",
        media_type="text",
        media_url="",
        sticker_emoji="",
        created_at=datetime.now(tz=UTC) - timedelta(seconds=seconds_ago),
    )


def test_renderer_enqueues_messages():
    renderer = DisplayRenderer(theme=_theme(), dev_mode=True)
    renderer.enqueue_messages([_message("1"), _message("2")])
    displayed = renderer.update(duration_sec=100, mode="chat")
    assert displayed == []


def test_renderer_marks_messages_as_displayed_after_duration():
    renderer = DisplayRenderer(theme=_theme(), dev_mode=True)
    renderer.enqueue_messages([_message("1", seconds_ago=20)])
    displayed = renderer.update(duration_sec=0, mode="chat")
    assert displayed == ["1"]
