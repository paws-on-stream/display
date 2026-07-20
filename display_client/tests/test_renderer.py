from datetime import UTC, datetime, timedelta

import pygame
import pytest
from PIL import Image

from display_client.models import DisplayMessage
from display_client.renderer import DisplayRenderer
from display_client.theme import Theme


def _theme() -> Theme:
    return Theme(
        name="east-default",
        background_color=(0, 0, 0),
        bubble_color=(16, 16, 16),
        text_color=(255, 255, 255),
        accent_color=(255, 0, 0),
        ticker_color=(32, 32, 32),
        ticker_text_color=(240, 240, 240),
        font_name="freesansbold.ttf",
        font_size=24,
        ticker_padding_x=12,
        ticker_padding_y=8,
        ticker_width=80,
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


def test_renderer_requests_shutdown_for_window_close(monkeypatch):
    renderer = DisplayRenderer(theme=_theme(), dev_mode=True)
    close_event = pygame.event.Event(pygame.QUIT)
    monkeypatch.setattr(pygame.display, "get_init", lambda: True)
    monkeypatch.setattr(pygame.event, "get", lambda: [close_event])

    renderer.process_events()

    assert renderer.close_requested() is True


def test_renderer_requests_shutdown_for_escape(monkeypatch):
    renderer = DisplayRenderer(theme=_theme(), dev_mode=True)
    escape_event = pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE)
    monkeypatch.setattr(pygame.display, "get_init", lambda: True)
    monkeypatch.setattr(pygame.event, "get", lambda: [escape_event])

    renderer.process_events()

    assert renderer.close_requested() is True


def test_renderer_marks_messages_as_displayed_after_duration():
    renderer = DisplayRenderer(theme=_theme(), dev_mode=True)
    renderer.enqueue_messages([_message("1", seconds_ago=20)])
    renderer._queue[0].visible_since = datetime.now(tz=UTC) - timedelta(seconds=20)
    displayed = renderer.update(duration_sec=0, mode="chat")
    assert displayed
    assert displayed[0][0] == "1"
    assert displayed[0][1] >= 0


def test_renderer_decodes_animated_webp_with_frame_durations(tmp_path):
    path = tmp_path / "animation.webp"
    first = Image.new("RGBA", (8, 8), (255, 0, 0, 255))
    second = Image.new("RGBA", (8, 8), (0, 255, 0, 128))
    first.save(
        path,
        format="WEBP",
        save_all=True,
        append_images=[second],
        duration=[80, 120],
        loop=0,
        lossless=True,
    )
    renderer = DisplayRenderer(theme=_theme(), media_cache_dir=tmp_path / "cache")

    frames = renderer._fetch_webp_frames(str(path))

    assert len(frames) == 2
    assert [frame[2] for frame in frames] == [80, 120]
    renderer.stop()


def test_renderer_deduplicates_same_message_id():
    renderer = DisplayRenderer(theme=_theme(), dev_mode=True)
    renderer.enqueue_messages([_message("1"), _message("1")])
    displayed = renderer.update(duration_sec=100, mode="chat")
    assert displayed == []
    renderer._queue[0].visible_since = datetime.now(tz=UTC) - timedelta(seconds=1)
    displayed = renderer.update(duration_sec=0, mode="chat")
    assert [entry[0] for entry in displayed] == ["1"]


def test_waiting_chat_message_does_not_age_before_becoming_visible():
    renderer = DisplayRenderer(theme=_theme(), dev_mode=True)
    renderer.enqueue_messages([_message("1"), _message("2")])
    renderer._queue[0].visible_since = datetime.now(tz=UTC) - timedelta(seconds=20)

    displayed = renderer.update(duration_sec=1, mode="chat")

    assert [entry[0] for entry in displayed] == ["1"]
    assert renderer._queue[0].message.message_id == "2"
    assert renderer._queue[0].visible_since is None


def test_renderer_composes_one_frame_for_multiple_targets(monkeypatch):
    class DummyTarget:
        def __init__(self, luma_mode: bool):
            self.luma_mode = luma_mode
            self.width = 100
            self.height = 100
            self.blit_calls = 0
            self.present_calls = 0

        def fill(self, color):
            self.color = color

        def blit(self, surface, pos):
            self.blit_calls += 1

        def present(self):
            self.present_calls += 1

        def get_width(self):
            return self.width

        def get_height(self):
            return self.height

    renderer = DisplayRenderer(theme=_theme(), dev_mode=True, luma_mode=True)
    primary = DummyTarget(luma_mode=False)
    luma = DummyTarget(luma_mode=True)
    renderer._targets = [primary, luma]
    renderer._screen = primary
    renderer.enqueue_messages([_message("1")])

    compose_calls = {"count": 0}

    def fake_compose_chat_surface(**kwargs):
        compose_calls["count"] += 1
        return pygame.Surface((10, 10), pygame.SRCALPHA)

    monkeypatch.setattr(renderer, "_compose_chat_surface", fake_compose_chat_surface)

    displayed = renderer.update(duration_sec=100, mode="chat")

    assert displayed == []
    assert compose_calls["count"] == 1
    assert primary.present_calls == 1
    assert luma.present_calls == 1


def test_render_target_fill_adds_alpha_for_sdl_renderer():
    class DummyRenderer:
        def __init__(self):
            self.draw_color = None
            self.cleared = False

        def clear(self):
            self.cleared = True

    from display_client.renderer import _RenderTarget

    target = _RenderTarget(
        name="luma",
        luma_mode=True,
        width=10,
        height=10,
        renderer=DummyRenderer(),
    )

    target.fill((1, 2, 3))

    assert target.renderer.draw_color == (1, 2, 3, 255)
    assert target.renderer.cleared is True


def test_chat_mode_renders_media_and_caption_together(monkeypatch):
    class DummyTarget:
        def __init__(self):
            self.luma_mode = False

        def fill(self, color):
            self.color = color

        def blit(self, surface, pos):
            self.blit_surface = surface
            self.blit_pos = pos

        def present(self):
            self.presented = True

        def get_width(self):
            return 200

        def get_height(self):
            return 100

    renderer = DisplayRenderer(theme=_theme(), dev_mode=True)
    target = DummyTarget()
    renderer._targets = [target]
    renderer._screen = target
    renderer.enqueue_messages(
        [
            DisplayMessage(
                message_id="m1",
                display_name="Fox",
                content="Caption",
                media_type="photo",
                media_url="http://example.com/image.png",
                sticker_emoji="",
                created_at=datetime.now(tz=UTC),
            )
        ]
    )

    text_surface = pygame.Surface((60, 10), pygame.SRCALPHA)
    text_surface.fill((255, 0, 0, 255))
    media_surface = pygame.Surface((40, 20), pygame.SRCALPHA)
    media_surface.fill((0, 0, 255, 255))
    monkeypatch.setattr(
        renderer,
        "_load_message_media_surface",
        lambda message: media_surface,
    )
    monkeypatch.setattr(
        renderer,
        "_render_text_surface",
        lambda text, color=None: text_surface,
    )

    displayed = renderer.update(duration_sec=100, mode="chat")

    assert displayed == []
    assert target.blit_surface.get_width() >= 60
    assert target.blit_surface.get_height() > 20
    assert target.blit_surface.get_at((16, 10))[:3] == (255, 0, 0)
    assert target.blit_surface.get_at((28, 28))[:3] == (0, 0, 255)


def test_media_surface_is_scaled_to_fit_bubble(monkeypatch):
    class DummyTarget:
        def __init__(self):
            self.luma_mode = False

        def fill(self, color):
            self.color = color

        def blit(self, surface, pos):
            self.blit_surface = surface
            self.blit_pos = pos

        def present(self):
            self.presented = True

        def get_width(self):
            return 200

        def get_height(self):
            return 100

    renderer = DisplayRenderer(theme=_theme(), dev_mode=True)
    target = DummyTarget()
    renderer._targets = [target]
    renderer._screen = target
    renderer.enqueue_messages(
        [
            DisplayMessage(
                message_id="m2",
                display_name="Fox",
                content="Caption",
                media_type="photo",
                media_url="http://example.com/image.png",
                sticker_emoji="",
                created_at=datetime.now(tz=UTC),
            )
        ]
    )

    monkeypatch.setattr(
        renderer,
        "_load_surface_from_url",
        lambda url: pygame.Surface((1000, 800), pygame.SRCALPHA),
    )
    monkeypatch.setattr(
        renderer,
        "_render_text_surface",
        lambda text, color=None: pygame.Surface((60, 10), pygame.SRCALPHA),
    )

    renderer.update(duration_sec=100, mode="chat")

    assert target.blit_surface.get_width() <= 200
    assert target.blit_surface.get_height() <= 140


def test_media_chat_leaves_bottom_reserve(monkeypatch):
    class DummyTarget:
        def __init__(self):
            self.luma_mode = False

        def fill(self, color):
            self.color = color

        def blit(self, surface, pos):
            self.blit_surface = surface
            self.blit_pos = pos

        def present(self):
            self.presented = True

        def get_width(self):
            return 200

        def get_height(self):
            return 120

    renderer = DisplayRenderer(theme=_theme(), dev_mode=True)
    target = DummyTarget()
    renderer._targets = [target]
    renderer._screen = target
    renderer.enqueue_messages(
        [
            DisplayMessage(
                message_id="m3",
                display_name="Fox",
                content="Caption",
                media_type="photo",
                media_url="http://example.com/image.png",
                sticker_emoji="",
                created_at=datetime.now(tz=UTC),
            )
        ]
    )

    monkeypatch.setattr(
        renderer,
        "_load_message_media_surface",
        lambda message: pygame.Surface((120, 70), pygame.SRCALPHA),
    )
    monkeypatch.setattr(
        renderer,
        "_render_text_surface",
        lambda text, color=None: pygame.Surface((60, 10), pygame.SRCALPHA),
    )

    renderer.update(duration_sec=100, mode="chat")

    assert target.blit_surface.get_height() > 70 + 10


def test_media_chat_uses_bottom_frame_height_as_gap(monkeypatch):
    class DummyTarget:
        def __init__(self):
            self.luma_mode = False

        def fill(self, color):
            self.color = color

        def blit(self, surface, pos):
            self.blit_surface = surface
            self.blit_pos = pos

        def present(self):
            self.presented = True

        def get_width(self):
            return 200

        def get_height(self):
            return 120

    renderer = DisplayRenderer(theme=_theme(), dev_mode=True)
    renderer._frame_assets = (
        pygame.Surface((140, 18), pygame.SRCALPHA),
        pygame.Surface((140, 20), pygame.SRCALPHA),
        pygame.Surface((140, 26), pygame.SRCALPHA),
    )
    target = DummyTarget()
    renderer._targets = [target]
    renderer._screen = target
    renderer.enqueue_messages(
        [
            DisplayMessage(
                message_id="m4",
                display_name="Fox",
                content="Caption",
                media_type="photo",
                media_url="http://example.com/image.png",
                sticker_emoji="",
                created_at=datetime.now(tz=UTC),
            )
        ]
    )

    monkeypatch.setattr(
        renderer,
        "_load_message_media_surface",
        lambda message: pygame.Surface((120, 40), pygame.SRCALPHA),
    )
    monkeypatch.setattr(
        renderer,
        "_render_text_surface",
        lambda text, color=None: pygame.Surface((60, 10), pygame.SRCALPHA),
    )

    renderer.update(duration_sec=100, mode="chat")

    assert target.blit_surface.get_height() >= 40 + 10 + 26


def test_renderer_rejects_non_webp_media(tmp_path):
    path = tmp_path / "video.mp4"
    path.write_bytes(b"not-a-webp")
    renderer = DisplayRenderer(theme=_theme(), media_cache_dir=tmp_path / "cache")

    with pytest.raises(ValueError, match="only WebP"):
        renderer._fetch_webp_frames(str(path))

    renderer.stop()


def test_ticker_messages_start_at_beginning_and_disappear(monkeypatch):
    class DummyTarget:
        def __init__(self):
            self.luma_mode = False

        def fill(self, color):
            self.color = color

        def blit(self, surface, pos):
            self.blit_pos = pos

        def present(self):
            self.presented = True

        def get_width(self):
            return 100

        def get_height(self):
            return 50

    renderer = DisplayRenderer(theme=_theme(), dev_mode=True)
    target = DummyTarget()
    renderer._targets = [target]
    renderer._screen = target
    renderer.enqueue_messages(
        [
            DisplayMessage(
                message_id="1",
                display_name="Fox",
                content="First",
                media_type="text",
                media_url="",
                sticker_emoji="",
                created_at=datetime.now(tz=UTC),
            ),
        ]
    )

    seen_texts: list[str] = []

    def fake_render_text_surface(text, color=None):
        seen_texts.append(text)
        return pygame.Surface((10, 10), pygame.SRCALPHA)

    monkeypatch.setattr(renderer, "_render_text_surface", fake_render_text_surface)

    renderer.update(duration_sec=100, mode="crawling", scroll_speed_px=0)
    assert seen_texts == ["Fox: First"]
    assert len(renderer._queue) == 0
    assert len(renderer._ticker_active_entries) == 1
    assert renderer._ticker_active_entries[0].offset_x >= 80

    renderer.enqueue_messages(
        [
            DisplayMessage(
                message_id="2",
                display_name="Fox",
                content="Second",
                media_type="text",
                media_url="",
                sticker_emoji="",
                created_at=datetime.now(tz=UTC),
            ),
        ]
    )
    renderer.update(duration_sec=100, mode="crawling", scroll_speed_px=0)
    assert seen_texts == ["Fox: First", "Fox: Second"]
    assert len(renderer._ticker_active_entries) == 2
    first, second = renderer._ticker_active_entries
    assert second.offset_x >= (
        first.offset_x + first.width + renderer.theme.ticker_padding_x
    )

    renderer.update(duration_sec=100, mode="crawling", scroll_speed_px=1000)
    assert len(renderer._ticker_active_entries) == 0


def test_ticker_entries_are_reported_as_displayed_when_finished(monkeypatch):
    class DummyTarget:
        def __init__(self):
            self.luma_mode = False

        def fill(self, color):
            self.color = color

        def blit(self, surface, pos):
            self.blit_pos = pos

        def present(self):
            self.presented = True

        def get_width(self):
            return 100

        def get_height(self):
            return 50

    renderer = DisplayRenderer(theme=_theme(), dev_mode=True)
    target = DummyTarget()
    renderer._targets = [target]
    renderer._screen = target
    renderer.enqueue_messages([_message("1")])

    monkeypatch.setattr(
        renderer,
        "_render_text_surface",
        lambda text, color=None: pygame.Surface((10, 10), pygame.SRCALPHA),
    )

    displayed = renderer.update(duration_sec=100, mode="crawling", scroll_speed_px=1000)

    assert displayed
    assert displayed[0][0] == "1"
