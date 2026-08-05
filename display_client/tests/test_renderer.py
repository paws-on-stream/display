from dataclasses import replace
from datetime import UTC, datetime, timedelta
from io import BytesIO
from types import SimpleNamespace

import httpx
import pygame
import pytest
from PIL import Image

from display_client.models import DisplayMessage
from display_client.renderer import DisplayRenderer
from display_client.theme import ChatElement, Theme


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


def _webp_bytes(
    *,
    size: tuple[int, int] = (8, 8),
    color: tuple[int, int, int, int] = (255, 0, 0, 255),
) -> bytes:
    output = BytesIO()
    Image.new("RGBA", size, color).save(output, format="WEBP", lossless=True)
    return output.getvalue()


def test_renderer_enqueues_messages():
    renderer = DisplayRenderer(theme=_theme(), dev_mode=True)
    renderer.enqueue_messages([_message("1"), _message("2")])
    displayed = renderer.update(duration_sec=100, mode="chat")
    assert displayed == []


def test_template_text_uses_rendered_glyph_height_to_avoid_clipping(monkeypatch):
    renderer = DisplayRenderer(theme=_theme(), dev_mode=True)
    glyph = pygame.Surface((10, 40), pygame.SRCALPHA)
    font = SimpleNamespace(render=lambda *_: glyph)
    element = ChatElement(
        field="content",
        color=(255, 255, 255),
        font_size=24,
        wrap=True,
        line_spacing=4,
    )
    monkeypatch.setattr(renderer, "_styled_font", lambda *_, **__: font)

    surface = renderer._render_markup_surface("y", element=element, max_width=100)

    assert surface.get_height() == 44


def test_renderer_renders_color_emoji_inline_with_text():
    pygame.font.init()
    renderer = DisplayRenderer(theme=_theme(), dev_mode=True)
    renderer._reload_font()

    surface = renderer._render_text_surface("Hallo 🐾")

    assert surface is not None
    assert surface.get_width() > 24
    assert surface.get_height() >= 24


def test_template_and_ticker_use_the_inline_emoji_renderer():
    pygame.font.init()
    renderer = DisplayRenderer(theme=_theme(), dev_mode=True)
    renderer._reload_font()
    element = ChatElement(
        field="content",
        color=(255, 255, 255),
        font_size=24,
        wrap=True,
    )

    template_surface = renderer._render_markup_surface(
        "Hallo 🐾", element=element, max_width=200
    )
    ticker_surface = renderer._render_text_surface("Ticker 🐾", ticker=True)

    assert template_surface is not None
    assert ticker_surface is not None


def test_sticker_emoji_uses_large_offline_emoji_surface():
    pygame.font.init()
    renderer = DisplayRenderer(theme=_theme(), dev_mode=True)
    renderer._reload_font()
    renderer._screen = type(
        "Screen",
        (),
        {"get_width": lambda self: 1920, "get_height": lambda self: 1080},
    )()
    message = replace(_message("sticker"), media_type="sticker", sticker_emoji="🐾")

    surface = renderer._load_message_media_surface(message)

    assert surface is not None
    assert surface.get_size() == (194, 194)


def test_media_fills_east_bubble_width_and_preserves_aspect_ratio():
    renderer = DisplayRenderer(
        theme=replace(_theme(), frame_padding_x=45, media_max_height=400),
        dev_mode=True,
    )
    renderer._screen = type("Screen", (), {"get_height": lambda self: 1080})()

    target = renderer._media_target_size(pygame.Surface((1600, 900)))

    assert target == (610, 343)


def test_portrait_media_is_limited_by_theme_height():
    renderer = DisplayRenderer(
        theme=replace(_theme(), frame_padding_x=45, media_max_height=400),
        dev_mode=True,
    )
    renderer._screen = type("Screen", (), {"get_height": lambda self: 1080})()

    target = renderer._media_target_size(pygame.Surface((600, 1200)))

    assert target == (200, 400)


def test_animated_media_frames_share_one_target_size():
    renderer = DisplayRenderer(
        theme=replace(_theme(), frame_padding_x=45, media_max_height=400),
        dev_mode=True,
    )
    renderer._screen = type("Screen", (), {"get_height": lambda self: 1080})()
    target = renderer._media_target_size(pygame.Surface((1600, 900)))

    frames = [
        renderer._fit_media_surface(pygame.Surface((1600, 900)), target_size=target),
        renderer._fit_media_surface(pygame.Surface((1600, 900)), target_size=target),
    ]

    assert [frame.get_size() for frame in frames] == [(610, 343), (610, 343)]


def test_template_centers_media_regardless_of_its_declared_alignment(monkeypatch):
    media = pygame.Surface((200, 100), pygame.SRCALPHA)
    media.fill((255, 0, 0, 255))
    renderer = DisplayRenderer(
        theme=replace(
            _theme(),
            chat_max_width=610,
            chat_elements=(
                ChatElement("display_name", (255, 255, 255), 24),
                ChatElement("media", (255, 255, 255), 24, alignment="left"),
            ),
        ),
        dev_mode=True,
    )
    monkeypatch.setattr(
        renderer,
        "_render_markup_surface",
        lambda *_args, **_kwargs: pygame.Surface((100, 10), pygame.SRCALPHA),
    )
    monkeypatch.setattr(
        renderer,
        "_load_message_media_surface",
        lambda *_args, **_kwargs: media,
    )

    surface = renderer._compose_template_content_surface(_message("media"))

    assert surface.get_width() == 578
    assert surface.get_at((189, 10)) == (255, 0, 0, 255)
    assert surface.get_at((0, 10)).a == 0


def test_media_only_legacy_content_centers_a_narrow_sticker(monkeypatch):
    renderer = DisplayRenderer(
        theme=replace(_theme(), chat_max_width=700, frame_padding_x=45),
        dev_mode=True,
    )
    media = pygame.Surface((200, 100), pygame.SRCALPHA)
    media.fill((255, 0, 0, 255))
    monkeypatch.setattr(renderer, "_load_message_media_surface", lambda _: media)
    message = replace(_message("sticker"), media_type="sticker")

    surface = renderer._compose_message_content_surface(message)

    assert surface.get_width() == 610
    assert surface.get_at((205, 0)) == (255, 0, 0, 255)


def test_segmented_vertical_frame_tiles_middle_and_keeps_cap_heights():
    renderer = DisplayRenderer(theme=_theme(), dev_mode=True)
    top = pygame.Surface((2, 2), pygame.SRCALPHA)
    middle = pygame.Surface((2, 2), pygame.SRCALPHA)
    bottom = pygame.Surface((2, 3), pygame.SRCALPHA)
    top.fill((255, 0, 0, 255))
    middle.set_at((0, 0), (0, 255, 0, 255))
    middle.set_at((0, 1), (0, 0, 255, 255))
    bottom.fill((255, 255, 0, 255))

    panel = renderer._build_framed_panel(
        width=6,
        height=10,
        frame_assets=(top, middle, bottom),
    )

    assert panel.get_height() == 10
    assert panel.get_at((0, 0))[:3] == (255, 0, 0)
    assert panel.get_at((0, 2))[:3] == (0, 255, 0)
    assert panel.get_at((0, 3))[:3] == (0, 0, 255)
    assert panel.get_at((0, 4))[:3] == (0, 255, 0)
    assert panel.get_at((0, 7))[:3] == (255, 255, 0)


def test_crawling_speed_preserves_legacy_velocity_at_50_hz():
    renderer = DisplayRenderer(theme=_theme(), dev_mode=True, render_fps=50)
    entry = SimpleNamespace(
        text_surface=pygame.Surface((10, 10), pygame.SRCALPHA),
        offset_x=100.0,
    )

    renderer._build_ticker_panel([entry], panel_w=200, scroll_speed_px=3)

    assert entry.offset_x == pytest.approx(96.4)


def test_empty_crawling_ticker_is_rendered_when_theme_requests_it():
    renderer = DisplayRenderer(
        theme=replace(_theme(), ticker_always_visible=True), dev_mode=True
    )
    renderer._screen = type("Screen", (), {"get_width": lambda self: 200})()

    panel = renderer._compose_ticker_surface(scroll_speed_px=3)

    assert panel is not None
    assert panel.get_width() == 120


def test_ticker_height_does_not_change_with_its_entries():
    renderer = DisplayRenderer(
        theme=replace(
            _theme(),
            ticker_always_visible=True,
            ticker_font_size=40,
            ticker_padding_y=8,
        ),
        dev_mode=True,
    )
    entry = SimpleNamespace(
        text_surface=pygame.Surface((40, 10), pygame.SRCALPHA), offset_x=0.0
    )

    empty = renderer._build_ticker_panel([], panel_w=120, scroll_speed_px=0)
    populated = renderer._build_ticker_panel([entry], panel_w=120, scroll_speed_px=0)

    assert empty.get_height() == populated.get_height() == 56


def test_ticker_width_compensates_for_its_scale():
    renderer = DisplayRenderer(
        theme=replace(_theme(), ticker_width=-20, ticker_scale=0.6), dev_mode=True
    )
    renderer._screen = type("Screen", (), {"get_width": lambda self: 200})()

    assert renderer._resolve_ticker_panel_width() == 300


def test_luma_mask_preserves_alpha_for_fade_synchronization():
    renderer = DisplayRenderer(theme=_theme(), dev_mode=True)
    source = pygame.Surface((2, 1), pygame.SRCALPHA)
    source.set_at((0, 0), (32, 64, 96, 128))
    source.set_at((1, 0), (0, 0, 0, 0))

    luma = renderer._to_luma_mask(source)

    assert luma.get_at((0, 0)) == (255, 255, 255, 128)
    assert luma.get_at((1, 0)).a == 0


def test_skip_current_discards_only_the_front_chat_entry():
    renderer = DisplayRenderer(theme=_theme(), dev_mode=True)
    renderer.enqueue_messages([_message("first"), _message("second")])

    skipped = renderer.skip_current(mode="chat")

    assert skipped == ("first", 0)
    assert [entry.message.message_id for entry in renderer._queue] == ["second"]


def test_skip_current_discards_leftmost_active_crawling_entry():
    renderer = DisplayRenderer(theme=_theme(), dev_mode=True)
    renderer._ticker_active_entries.extend(
        [
            SimpleNamespace(message=_message("first")),
            SimpleNamespace(message=_message("second")),
        ]
    )
    renderer._queued_ids.update({"first", "second"})

    skipped = renderer.skip_current(mode="crawling")

    assert skipped == ("first", 0)
    assert [entry.message.message_id for entry in renderer._ticker_active_entries] == [
        "second"
    ]


def test_ticker_panel_draws_rounded_border_and_clips_its_corners():
    renderer = DisplayRenderer(
        theme=replace(
            _theme(),
            ticker_always_visible=True,
            ticker_border_color=(56, 189, 248),
            ticker_border_width=2,
            ticker_border_radius=12,
        ),
        dev_mode=True,
    )

    panel = renderer._build_ticker_panel([], panel_w=120, scroll_speed_px=0)

    assert panel.get_at((0, 0)).a == 0
    assert panel.get_at((0, 20))[:3] == (56, 189, 248)
    assert panel.get_at((60, 20))[:3] == (32, 32, 32)


def test_ticker_shadow_keeps_panel_anchor_and_is_skipped_for_luma(monkeypatch):
    class Target:
        def __init__(self, *, luma_mode):
            self.luma_mode = luma_mode
            self.blits = []

        def get_width(self):
            return 200

        def get_height(self):
            return 100

        def blit(self, surface, position):
            self.blits.append((surface, position))

    theme = replace(
        _theme(),
        ticker_always_visible=True,
        ticker_shadow_opacity=0.35,
        ticker_shadow_offset_y=12,
        ticker_shadow_blur=32,
    )
    renderer = DisplayRenderer(theme=theme, dev_mode=True)
    primary = Target(luma_mode=False)
    renderer._screen = primary
    renderer._render_ticker(scroll_speed_px=0)

    assert len(primary.blits) == 2
    panel_position = primary.blits[-1][1]
    shadow_position = primary.blits[0][1]
    assert shadow_position[0] < panel_position[0]
    assert shadow_position[1] < panel_position[1]

    luma = Target(luma_mode=True)
    renderer._screen = luma
    monkeypatch.setattr(
        renderer,
        "_build_ticker_shadow",
        lambda panel: pytest.fail("luma output must not render the ticker shadow"),
    )
    renderer._render_ticker(scroll_speed_px=0)

    assert len(luma.blits) == 1


def test_update_renders_ticker_shadow_only_on_primary_output():
    class Target:
        def __init__(self, *, luma_mode):
            self.luma_mode = luma_mode
            self.blits = []

        def fill(self, color):
            pass

        def present(self):
            pass

        def get_width(self):
            return 200

        def get_height(self):
            return 100

        def blit(self, surface, position):
            self.blits.append((surface, position))

    renderer = DisplayRenderer(
        theme=replace(
            _theme(),
            ticker_always_visible=True,
            ticker_shadow_opacity=0.35,
            ticker_shadow_offset_y=12,
            ticker_shadow_blur=32,
        ),
        dev_mode=True,
    )
    primary = Target(luma_mode=False)
    luma = Target(luma_mode=True)
    renderer._targets = [primary, luma]
    renderer._screen = primary

    renderer.update(duration_sec=10, mode="crawling", scroll_speed_px=0)

    assert len(primary.blits) == 2
    assert len(luma.blits) == 1


def test_crawling_skips_and_acknowledges_non_text_messages(monkeypatch):
    renderer = DisplayRenderer(theme=_theme(), dev_mode=True)
    renderer._targets = [
        type(
            "Target",
            (),
            {
                "luma_mode": False,
                "fill": lambda self, color: None,
                "blit": lambda self, surface, pos: None,
                "present": lambda self: None,
                "get_width": lambda self: 200,
                "get_height": lambda self: 100,
            },
        )()
    ]
    renderer._screen = renderer._targets[0]
    messages = [
        DisplayMessage(
            message_id=media_type,
            display_name="Fox",
            content="caption",
            media_type=media_type,
            media_url="https://media.example/item.webp",
            sticker_emoji="☕" if media_type == "sticker" else "",
            created_at=datetime.now(tz=UTC),
        )
        for media_type in ("photo", "gif", "sticker")
    ]
    messages.append(_message("text"))
    renderer.enqueue_messages(messages)
    rendered_texts = []

    def render_text(text, color=None, *, ticker=False):
        rendered_texts.append(text)
        return pygame.Surface((10, 10), pygame.SRCALPHA)

    monkeypatch.setattr(renderer, "_render_text_surface", render_text)

    displayed = renderer.update(
        duration_sec=100,
        mode="crawling",
        scroll_speed_px=0,
    )

    assert displayed == [("photo", 0), ("gif", 0), ("sticker", 0)]
    assert rendered_texts == ["Fox: Hello"]
    assert [entry.message.message_id for entry in renderer._ticker_active_entries] == [
        "text"
    ]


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


def test_renderer_decodes_static_webp_and_preserves_alpha(tmp_path):
    path = tmp_path / "static.webp"
    path.write_bytes(_webp_bytes(color=(12, 34, 56, 77)))
    renderer = DisplayRenderer(theme=_theme(), media_cache_dir=tmp_path / "cache")

    frames = renderer._fetch_webp_frames(str(path))

    assert len(frames) == 1
    assert frames[0][1] == (8, 8)
    assert frames[0][0][3] == 77
    renderer.stop()


@pytest.mark.parametrize("content_type", [None, "image/png", "IMAGE/PNG"])
def test_renderer_requires_webp_mime_type(monkeypatch, tmp_path, content_type):
    headers = {} if content_type is None else {"content-type": content_type}
    response = httpx.Response(
        200,
        headers=headers,
        content=_webp_bytes(),
        request=httpx.Request("GET", "https://media.example/a.webp"),
    )
    monkeypatch.setattr(httpx, "get", lambda *args, **kwargs: response)
    renderer = DisplayRenderer(
        theme=_theme(),
        media_cache_dir=tmp_path / "cache",
        allowed_media_hosts=("media.example",),
    )

    with pytest.raises(ValueError, match="content type"):
        renderer._fetch_webp_frames("https://media.example/a.webp")

    renderer.stop()


def test_renderer_accepts_webp_mime_with_parameters(monkeypatch, tmp_path):
    response = httpx.Response(
        200,
        headers={"content-type": "Image/WebP; charset=binary"},
        content=_webp_bytes(),
        request=httpx.Request("GET", "https://media.example/a.webp"),
    )
    monkeypatch.setattr(httpx, "get", lambda *args, **kwargs: response)
    renderer = DisplayRenderer(
        theme=_theme(),
        media_cache_dir=tmp_path / "cache",
        allowed_media_hosts=("media.example",),
    )

    frames = renderer._fetch_webp_frames("https://media.example/a.webp")

    assert len(frames) == 1
    renderer.stop()


def test_renderer_rejects_redirects(monkeypatch, tmp_path):
    response = httpx.Response(
        302,
        headers={"location": "https://media.example/final.webp"},
        request=httpx.Request("GET", "https://media.example/a.webp"),
    )
    monkeypatch.setattr(httpx, "get", lambda *args, **kwargs: response)
    renderer = DisplayRenderer(
        theme=_theme(),
        media_cache_dir=tmp_path / "cache",
        allowed_media_hosts=("media.example",),
    )

    with pytest.raises(ValueError, match="redirects"):
        renderer._fetch_webp_frames("https://media.example/a.webp")

    renderer.stop()


def test_renderer_rejects_oversized_remote_response(monkeypatch, tmp_path):
    response = httpx.Response(
        200,
        headers={"content-type": "image/webp"},
        content=b"x" * (10 * 1024 * 1024 + 1),
        request=httpx.Request("GET", "https://media.example/large.webp"),
    )
    monkeypatch.setattr(httpx, "get", lambda *args, **kwargs: response)
    renderer = DisplayRenderer(
        theme=_theme(),
        media_cache_dir=tmp_path / "cache",
        allowed_media_hosts=("media.example",),
    )

    with pytest.raises(ValueError, match="10 MB"):
        renderer._fetch_webp_frames("https://media.example/large.webp")

    renderer.stop()


def test_renderer_rejects_oversized_cached_or_local_file(tmp_path):
    path = tmp_path / "large.webp"
    path.write_bytes(b"x" * (10 * 1024 * 1024 + 1))
    renderer = DisplayRenderer(theme=_theme(), media_cache_dir=tmp_path / "cache")

    with pytest.raises(ValueError, match="10 MB"):
        renderer._fetch_webp_frames(str(path))

    renderer.stop()


def test_renderer_rejects_excessive_dimensions(tmp_path):
    path = tmp_path / "wide.webp"
    path.write_bytes(_webp_bytes(size=(1281, 1)))
    renderer = DisplayRenderer(theme=_theme(), media_cache_dir=tmp_path / "cache")

    with pytest.raises(ValueError, match="1280x1280"):
        renderer._fetch_webp_frames(str(path))

    renderer.stop()


def test_renderer_rejects_animation_over_ten_seconds(tmp_path):
    path = tmp_path / "long.webp"
    first = Image.new("RGBA", (2, 2), (255, 0, 0, 255))
    second = Image.new("RGBA", (2, 2), (0, 255, 0, 255))
    first.save(
        path,
        format="WEBP",
        save_all=True,
        append_images=[second],
        duration=[6000, 6000],
        loop=0,
        lossless=True,
    )
    renderer = DisplayRenderer(theme=_theme(), media_cache_dir=tmp_path / "cache")

    with pytest.raises(ValueError, match="10 seconds"):
        renderer._fetch_webp_frames(str(path))

    renderer.stop()


def test_renderer_rejects_animation_over_150_frames(tmp_path):
    path = tmp_path / "many-frames.webp"
    frames = [
        Image.new("RGBA", (2, 2), (index, 255 - index, index // 2, 255))
        for index in range(151)
    ]
    frames[0].save(
        path,
        format="WEBP",
        save_all=True,
        append_images=frames[1:],
        duration=20,
        loop=0,
        lossless=True,
    )
    renderer = DisplayRenderer(theme=_theme(), media_cache_dir=tmp_path / "cache")

    with pytest.raises(ValueError, match="150 frames"):
        renderer._fetch_webp_frames(str(path))

    renderer.stop()


@pytest.mark.parametrize(
    ("host", "allowed", "error"),
    [
        ("blocked.example", ("media.example",), "not allowed"),
        ("127.0.0.1", ("127.0.0.1",), "private or local"),
        ("169.254.1.2", ("169.254.1.2",), "private or local"),
    ],
)
def test_renderer_rejects_unsafe_media_hosts(host, allowed, error, tmp_path):
    renderer = DisplayRenderer(
        theme=_theme(),
        media_cache_dir=tmp_path / "cache",
        allowed_media_hosts=allowed,
    )

    with pytest.raises(ValueError, match=error):
        renderer._validate_media_host(host)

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
    assert target.blit_surface.get_at((320, 10))[:3] == (255, 0, 0)
    assert target.blit_surface.get_at((330, 30))[:3] == (0, 0, 255)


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

    def fake_render_text_surface(text, color=None, *, ticker=False):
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
        lambda text, color=None, *, ticker=False: pygame.Surface(
            (10, 10), pygame.SRCALPHA
        ),
    )

    displayed = renderer.update(duration_sec=100, mode="crawling", scroll_speed_px=1000)

    assert displayed
    assert displayed[0][0] == "1"
