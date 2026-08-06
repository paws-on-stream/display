import hashlib
import ipaddress
import logging
import re
import time
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx
from PIL import Image, ImageSequence, UnidentifiedImageError

from display_client.emoji_assets import EmojiAssets
from display_client.models import DisplayMessage
from display_client.theme import Theme

try:
    import pygame
    from pygame._sdl2 import video as sdl_video
except ImportError:  # pragma: no cover - handled in runtime only
    pygame = None
    sdl_video = None

LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class _RenderEntry:
    message: DisplayMessage
    queued_at: datetime
    visible_since: datetime | None = None


@dataclass(slots=True)
class _TickerEntry:
    message: DisplayMessage
    visible_since: datetime
    offset_x: float
    width: int
    text_surface: object | None = None


@dataclass(slots=True)
class _AnimatedSurface:
    frames: list[object]
    durations_ms: list[int]
    started_at: float

    def current(self):
        if len(self.frames) == 1:
            return self.frames[0]
        total = sum(self.durations_ms)
        if total <= 0:
            return self.frames[0]
        elapsed = int((time.monotonic() - self.started_at) * 1000) % total
        cursor = 0
        for frame, duration in zip(self.frames, self.durations_ms, strict=True):
            cursor += duration
            if elapsed < cursor:
                return frame
        return self.frames[-1]


@dataclass(slots=True)
class _RenderTarget:
    name: str
    luma_mode: bool
    width: int
    height: int
    surface: object | None = None
    renderer: object | None = None
    window: object | None = None

    def fill(self, color) -> None:
        if self.surface is not None:
            self.surface.fill(color)
            return
        if len(color) == 3:
            color = (*color, 255)
        self.renderer.draw_color = color
        self.renderer.clear()

    def blit(self, surface, pos) -> None:
        if self.surface is not None:
            self.surface.blit(surface, pos)
            return
        texture = sdl_video.Texture.from_surface(self.renderer, surface)
        texture.draw(dstrect=pos)

    def present(self) -> None:
        if self.surface is not None:
            pygame.display.flip()
            return
        self.renderer.present()

    def get_width(self) -> int:
        return self.width

    def get_height(self) -> int:
        return self.height

    def destroy(self) -> None:
        if self.window is not None:
            self.window.destroy()


class DisplayRenderer:
    def __init__(
        self,
        *,
        theme: Theme,
        dev_mode: bool = False,
        display_index: int = 0,
        luma_display_index: int = 1,
        luma_mode: bool = False,
        media_cache_dir: Path | None = None,
        allowed_media_hosts: tuple[str, ...] = (),
        render_fps: int = 50,
    ):
        self.theme = theme
        self.dev_mode = dev_mode
        self.display_index = max(0, int(display_index))
        self.luma_display_index = max(0, int(luma_display_index))
        self.luma_mode = luma_mode
        self.media_cache_dir = media_cache_dir or Path("./media-cache")
        self.media_cache_dir.mkdir(parents=True, exist_ok=True)
        self.allowed_media_hosts = frozenset(allowed_media_hosts)
        self.render_fps = max(1, int(render_fps))
        self._queue: deque[_RenderEntry] = deque()
        self._queued_ids: set[str] = set()
        self._screen = None
        self._targets: list[_RenderTarget] = []
        self._font = None
        self._font_backend: str | None = None
        self._ticker_font = None
        self._ticker_font_backend: str | None = None
        self._ticker_line_height = self.theme.ticker_font_size or self.theme.font_size
        self._frame_assets: tuple[object, object, object] | None = None
        self._ticker_frame_assets: tuple[object, object, object] | None = None
        self._ticker_active_entries: deque[_TickerEntry] = deque()
        self._ticker_panel_width = 0
        self._media_surface_cache: dict[str, object] = {}
        self._styled_font_cache: dict[tuple[int, bool, bool, bool], object] = {}
        self._emoji_assets = EmojiAssets()
        self._emoji_surface_cache: dict[tuple[str, int], object] = {}
        self._media_executor = ThreadPoolExecutor(
            max_workers=2,
            thread_name_prefix="media",
        )
        self._media_futures: dict[str, Future] = {}
        self._last_mode: str | None = None
        self._close_requested = False

    def start(self) -> None:
        if pygame is None:
            return
        pygame.init()
        if self.dev_mode:
            primary_surface = pygame.display.set_mode((1280, 720), pygame.RESIZABLE)
        else:
            primary_surface = pygame.display.set_mode(
                (1920, 1080),
                pygame.FULLSCREEN,
                display=self.display_index,
            )
        self._screen = _RenderTarget(
            name="primary",
            luma_mode=False,
            width=primary_surface.get_width(),
            height=primary_surface.get_height(),
            surface=primary_surface,
        )
        self._targets = [self._screen]
        if self.luma_mode:
            secondary = self._create_luma_target(
                width=self._screen.get_width(),
                height=self._screen.get_height(),
            )
            if secondary is not None:
                self._targets.append(secondary)
        self._reload_font()
        self._reload_frame_assets()

    def stop(self) -> None:
        self._media_executor.shutdown(wait=False, cancel_futures=True)
        for target in self._targets:
            target.destroy()
        self._targets.clear()
        if pygame is not None:
            pygame.quit()

    def _create_luma_target(self, *, width: int, height: int) -> _RenderTarget | None:
        if sdl_video is None:
            LOGGER.warning("pygame._sdl2 is unavailable, skipping luma output")
            return None
        try:
            x_offset = max(0, self.luma_display_index) * width
            if self.dev_mode:
                window = sdl_video.Window(
                    "Paws on Stream Display (Luma)",
                    size=(width, height),
                    position=(x_offset + 40, 40),
                    resizable=True,
                )
            else:
                window = sdl_video.Window(
                    "Paws on Stream Display (Luma)",
                    size=(width, height),
                    position=(x_offset, 0),
                    fullscreen_desktop=True,
                    borderless=True,
                )
            renderer = sdl_video.Renderer(window)
            window.show()
            return _RenderTarget(
                name="luma",
                luma_mode=True,
                width=width,
                height=height,
                renderer=renderer,
                window=window,
            )
        except Exception as exc:  # pragma: no cover - platform-specific
            LOGGER.warning("Unable to create luma output: %s", exc)
            return None

    def has_text_backend(self) -> bool:
        return self._font is not None and self._font_backend is not None

    def output_count(self) -> int:
        return len(self._targets)

    def close_requested(self) -> bool:
        return self._close_requested

    def process_events(self) -> None:
        if not pygame or not pygame.display.get_init():
            return
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                self._close_requested = True
                continue
            if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                self._close_requested = True
                continue
            if event.type == getattr(pygame, "WINDOWCLOSE", -1):
                self._close_requested = True
                continue
            if event.type in {
                getattr(pygame, "WINDOWRESIZED", -2),
                getattr(pygame, "WINDOWSIZECHANGED", -3),
            }:
                self._handle_window_resize(event)

    def _handle_window_resize(self, event) -> None:
        event_window_id = getattr(event, "window", None)
        for target in self._targets:
            if target.window is not None:
                if event_window_id is not None and target.window.id != event_window_id:
                    continue
                target.width, target.height = target.window.size
                return
        if self._targets and self._targets[0].surface is not None:
            surface = pygame.display.get_surface()
            if surface is not None:
                self._targets[0].surface = surface
                self._targets[0].width = surface.get_width()
                self._targets[0].height = surface.get_height()

    def set_theme(self, theme: Theme) -> None:
        self.theme = theme
        if pygame:
            self._reload_font()
            self._reload_frame_assets()
            self._emoji_surface_cache.clear()
            self._media_surface_cache.clear()
            for entry in self._ticker_active_entries:
                entry.text_surface = None

    def enqueue_messages(self, messages: list[DisplayMessage]) -> None:
        now = datetime.now(tz=UTC)
        for message in messages:
            if message.message_id in self._queued_ids:
                continue
            self._queue.append(_RenderEntry(message=message, queued_at=now))
            self._queued_ids.add(message.message_id)

    def update(
        self,
        *,
        duration_sec: int,
        mode: str,
        scroll_speed_px: int = 3,
    ) -> list[tuple[str, int]]:
        now = datetime.now(tz=UTC)
        displayed: list[tuple[str, int]] = []

        if self._last_mode and self._last_mode != mode:
            self._handle_mode_change(mode)
        self._last_mode = mode

        frame_surface = None
        if mode == "crawling":
            displayed.extend(self._activate_ticker_entries())

        show_empty_ticker = mode == "crawling" and self.theme.ticker_always_visible
        if self._targets and (
            self._queue or self._ticker_active_entries or show_empty_ticker
        ):
            self._screen = self._targets[0]
            if mode == "crawling":
                frame_surface = self._compose_ticker_surface(scroll_speed_px)
            else:
                frame_surface = self._compose_chat_surface(
                    now=now, duration_sec=duration_sec
                )

        if frame_surface is not None:
            scale = (
                self.theme.ticker_scale
                if mode == "crawling"
                else self.theme.bubble_scale
            )
            frame_surface = self._apply_scale(frame_surface, scale)

        for target in self._targets:
            self._screen = target
            background = (0, 0, 0) if target.luma_mode else self.theme.background_color
            target.fill(background)
            if frame_surface is not None:
                surface = frame_surface
                if target.luma_mode:
                    surface = self._to_luma_mask(surface)
                if mode == "crawling":
                    pos = self._resolve_position(
                        x=self.theme.ticker_x,
                        y=self.theme.ticker_y,
                        bubble_w=surface.get_width(),
                        bubble_h=surface.get_height(),
                    )
                else:
                    pos = self._resolve_position(
                        x=self.theme.message_x,
                        y=self.theme.message_y,
                        bubble_w=surface.get_width(),
                        bubble_h=surface.get_height(),
                    )
                if mode == "crawling" and not target.luma_mode:
                    shadow = self._build_ticker_shadow(surface)
                    if shadow is not None:
                        shadow_surface, margin_x, margin_y = shadow
                        target.blit(
                            shadow_surface,
                            (pos[0] - margin_x, pos[1] - margin_y),
                        )
                target.blit(surface, pos)
            target.present()

        if mode == "crawling":
            displayed.extend(self._drop_finished_ticker_entries())
        elif self._queue and self._queue[0].visible_since is not None:
            age = (now - self._queue[0].visible_since).total_seconds()
            lifetime = max(0, duration_sec) + (self.theme.fade_out_ms / 1000)
            if age >= lifetime:
                removed = self._queue.popleft()
                self._queued_ids.discard(removed.message.message_id)
                displayed.append((removed.message.message_id, max(0, int(age))))

        return displayed

    def _handle_mode_change(self, mode: str) -> None:
        if mode != "crawling" and self._ticker_active_entries:
            now = datetime.now(tz=UTC)
            entries = [
                _RenderEntry(message=item.message, queued_at=now)
                for item in self._ticker_active_entries
            ]
            self._ticker_active_entries.clear()
            self._queue.extendleft(reversed(entries))
            self._ticker_panel_width = 0
        elif mode == "crawling":
            for entry in self._queue:
                entry.visible_since = None

    def _compose_chat_surface(
        self,
        *,
        now: datetime | None = None,
        duration_sec: int = 0,
    ):
        if not self._queue:
            return None
        now = now or datetime.now(tz=UTC)
        bubbles: list[object] = []
        for entry in list(self._queue)[: self.theme.chat_max_visible_messages]:
            content_surface = self._compose_message_content_surface(entry.message)
            if content_surface is None:
                continue
            if entry.visible_since is None:
                entry.visible_since = now
            if self._frame_assets:
                bubble = self._render_framed_bubble(text_surface=content_surface)
            else:
                bubble = self._render_color_bubble(text_surface=content_surface)
            bubble = bubble.copy()
            bubble.set_alpha(self._chat_entry_alpha(entry, now, duration_sec))
            bubbles.append(bubble)
        if not bubbles:
            return None
        width = max(bubble.get_width() for bubble in bubbles)
        height = sum(bubble.get_height() for bubble in bubbles)
        height += self.theme.chat_gap * max(0, len(bubbles) - 1)
        stack = pygame.Surface((width, height), pygame.SRCALPHA)
        y = 0
        for bubble in bubbles:
            stack.blit(bubble, (0, y))
            y += bubble.get_height() + self.theme.chat_gap
        return stack

    def _chat_entry_alpha(
        self,
        entry: _RenderEntry,
        now: datetime,
        duration_sec: int,
    ) -> int:
        if entry.visible_since is None:
            return 255
        elapsed_ms = max(0, int((now - entry.visible_since).total_seconds() * 1000))
        if self.theme.fade_in_ms and elapsed_ms < self.theme.fade_in_ms:
            return max(0, min(255, int(255 * elapsed_ms / self.theme.fade_in_ms)))
        hold_ms = max(0, duration_sec * 1000)
        if self.theme.fade_out_ms and elapsed_ms > hold_ms:
            fade_elapsed = elapsed_ms - hold_ms
            return max(
                0,
                min(255, 255 - int(255 * fade_elapsed / self.theme.fade_out_ms)),
            )
        return 255

    def _compose_message_content_surface(self, message: DisplayMessage):
        if self.theme.chat_elements:
            return self._compose_template_content_surface(message)

        media_surface = self._load_message_media_surface(message)
        line = f"{message.display_name}: {message.content}"
        text_surface = self._render_text_surface(line)
        bottom_spacer = self._content_bottom_spacer()

        if media_surface is None and text_surface is None:
            return None
        if media_surface is None:
            return text_surface
        if text_surface is None:
            content_w = max(media_surface.get_width(), self._media_content_width())
            content_h = media_surface.get_height() + bottom_spacer
            surface = pygame.Surface((content_w, content_h), flags=pygame.SRCALPHA)
            surface.blit(
                media_surface,
                ((content_w - media_surface.get_width()) // 2, 0),
            )
            return surface

        gap = max(8, self.theme.frame_padding_y)
        content_w = max(
            media_surface.get_width(),
            text_surface.get_width(),
            self._media_content_width(),
        )
        content_h = (
            +text_surface.get_height()
            + gap
            + media_surface.get_height()
            + bottom_spacer
        )
        surface = pygame.Surface((content_w, content_h), flags=pygame.SRCALPHA)
        media_x = max(0, (content_w - media_surface.get_width()) // 2)
        text_x = max(0, (content_w - text_surface.get_width()) // 2)
        surface.blit(text_surface, (text_x, 0))
        surface.blit(media_surface, (media_x, text_surface.get_height() + gap))
        return surface

    def _compose_template_content_surface(self, message: DisplayMessage):
        blocks: list[tuple[object, object]] = []
        max_width = max(120, self.theme.chat_max_width)
        for element in self.theme.chat_elements:
            block = None
            if element.field == "media":
                block = self._load_message_media_surface(
                    message,
                    max_width=element.max_width,
                    max_height=element.max_height,
                )
            else:
                value = {
                    "display_name": message.display_name,
                    "content": message.content,
                    "sticker_emoji": message.sticker_emoji,
                }.get(element.field, "")
                if value:
                    block = self._render_markup_surface(
                        value,
                        element=element,
                        max_width=min(max_width, element.max_width or max_width),
                    )
                    if element.max_height and block.get_height() > element.max_height:
                        block = block.subsurface(
                            (0, 0, block.get_width(), element.max_height)
                        ).copy()
            if block is not None and block.get_width() > 0 and block.get_height() > 0:
                blocks.append((block, element))

        if not blocks:
            return None
        content_w = min(
            max_width,
            max(
                block.get_width() + element.margin_left + element.margin_right
                for block, element in blocks
            ),
        )
        if any(element.field == "media" for _, element in blocks):
            content_w = max(content_w, self._media_content_width())
        content_h = sum(
            block.get_height() + element.margin_top + element.margin_bottom
            for block, element in blocks
        )
        content_h += self._content_bottom_spacer()
        surface = pygame.Surface((content_w, max(1, content_h)), flags=pygame.SRCALPHA)
        y = 0
        for block, element in blocks:
            y += element.margin_top
            available_w = content_w - element.margin_left - element.margin_right
            alignment = "center" if element.field == "media" else element.alignment
            if alignment == "center":
                x = element.margin_left + (available_w - block.get_width()) // 2
            elif alignment == "right":
                x = content_w - element.margin_right - block.get_width()
            else:
                x = element.margin_left
            surface.blit(block, (max(0, x), y))
            y += block.get_height() + element.margin_bottom
        return surface

    def _render_markup_surface(self, text: str, *, element, max_width: int):
        segments = self._parse_markup(text)
        tokens: list[tuple[str, bool, bool, bool, bool]] = []
        for segment, bold, italic, code, strike in segments:
            for token in re.findall(r"\S+|\s+", segment):
                tokens.append((token, bold, italic, code, strike))

        lines: list[list[tuple[object, bool]]] = [[]]
        line_widths = [0]
        for token, bold, italic, code, strike in tokens:
            parts = token.split("\n") if "\n" in token else [token]
            for index, part in enumerate(parts):
                if index:
                    lines.append([])
                    line_widths.append(0)
                if not part:
                    continue
                font = self._styled_font(
                    element.font_size,
                    bold=element.bold or bold,
                    italic=element.italic or italic,
                    code=code,
                )
                rendered = self._render_inline_surface(
                    part,
                    color=element.color,
                    font=font,
                    backend="font",
                    emoji_size=element.font_size,
                )
                if (
                    element.wrap
                    and lines[-1]
                    and line_widths[-1] + rendered.get_width() > max_width
                    and not part.isspace()
                ):
                    lines.append([])
                    line_widths.append(0)
                if not (not lines[-1] and part.isspace()):
                    lines[-1].append((rendered, strike))
                    line_widths[-1] += rendered.get_width()

        # A font's rendered glyphs can be taller than its requested point size
        # (notably with bundled OpenType fonts).  Size each line from its actual
        # surfaces so descenders such as "y" and "g" are never clipped.
        fallback_line_height = max(1, element.font_size)
        line_heights = [
            max(
                fallback_line_height,
                *(rendered.get_height() for rendered, _ in line),
            )
            for line in lines
        ]
        width = max(1, min(max_width, max(line_widths, default=1)))
        output = pygame.Surface(
            (
                width,
                max(1, sum(line_heights) + len(lines) * element.line_spacing),
            ),
            pygame.SRCALPHA,
        )
        y = 0
        for line_index, line in enumerate(lines):
            x = 0
            for rendered, strike in line:
                output.blit(rendered, (x, y))
                if strike:
                    pygame.draw.line(
                        output,
                        element.color,
                        (x, y + rendered.get_height() // 2),
                        (x + rendered.get_width(), y + rendered.get_height() // 2),
                        2,
                    )
                x += rendered.get_width()
            y += line_heights[line_index] + element.line_spacing
        return output

    def _styled_font(self, size: int, *, bold: bool, italic: bool, code: bool):
        key = (size, bold, italic, code)
        cached = self._styled_font_cache.get(key)
        if cached is not None:
            return cached
        font_name = None if code else self.theme.font_name
        try:
            font = pygame.font.Font(font_name, size)
        except Exception:
            font = pygame.font.SysFont("monospace" if code else None, size)
        font.set_bold(bold)
        font.set_italic(italic)
        self._styled_font_cache[key] = font
        return font

    def _parse_markup(self, text: str):
        markers = (("~~", "strike"), ("*", "bold"), ("_", "italic"), ("`", "code"))
        state = {name: False for _, name in markers}
        result: list[tuple[str, bool, bool, bool, bool]] = []
        buffer: list[str] = []

        def flush() -> None:
            if buffer:
                result.append(
                    (
                        "".join(buffer),
                        state["bold"],
                        state["italic"],
                        state["code"],
                        state["strike"],
                    )
                )
                buffer.clear()

        index = 0
        while index < len(text):
            matched = False
            for marker, name in markers:
                has_closing_marker = text.find(marker, index + len(marker)) >= 0
                if text.startswith(marker, index) and (
                    state[name] or has_closing_marker
                ):
                    flush()
                    state[name] = not state[name]
                    index += len(marker)
                    matched = True
                    break
            if not matched:
                buffer.append(text[index])
                index += 1
        flush()
        return result

    def _content_bottom_spacer(self) -> int:
        if self._frame_assets:
            _, _, bottom = self._frame_assets
            return bottom.get_height()
        return max(16, self.theme.frame_padding_y * 2)

    def _load_message_media_surface(
        self,
        message: DisplayMessage,
        *,
        max_width: int = 0,
        max_height: int = 0,
    ):
        if message.media_type not in {"photo", "gif", "sticker"}:
            return None

        source_key = message.media_url or f"sticker:{message.sticker_emoji}"
        cache_key = f"{source_key}:{max_width}:{max_height}"
        if cache_key in self._media_surface_cache:
            cached = self._media_surface_cache[cache_key]
            return cached.current() if isinstance(cached, _AnimatedSurface) else cached

        surface = None
        if message.media_url:
            future = self._media_futures.get(source_key)
            if future is None:
                self._media_futures[source_key] = self._media_executor.submit(
                    self._fetch_webp_frames, message.media_url
                )
                return None
            if not future.done():
                return None
            self._media_futures.pop(source_key, None)
            try:
                decoded = future.result()
            except Exception as exc:
                LOGGER.warning(
                    "Unable to load media %s: %s",
                    message.media_url,
                    exc,
                )
                return None
            surface = self._materialize_webp(decoded)
        elif message.sticker_emoji:
            surface = self._render_text_surface(
                message.sticker_emoji,
                color=self.theme.text_color,
                emoji_size=self._sticker_emoji_size(),
            )

        if surface is None:
            return None

        is_emoji_fallback = not message.media_url and bool(message.sticker_emoji)
        if isinstance(surface, _AnimatedSurface):
            source_size = surface.frames[0].get_size()
            target_size = self._media_target_size(
                surface.frames[0], max_width=max_width, max_height=max_height
            )
            surface.frames = [
                self._fit_media_surface(frame, target_size=target_size)
                for frame in surface.frames
            ]
            LOGGER.info(
                "Rendered animated %s media: %sx%s -> %sx%s (limits %sx%s)",
                message.media_type,
                *source_size,
                *target_size,
                self._media_content_width(),
                self.theme.media_max_height,
            )
            self._media_surface_cache[cache_key] = surface
            return surface.current()
        source_size = surface.get_size()
        surface = self._fit_media_surface(
            surface,
            fill_width=not is_emoji_fallback,
            max_width=max_width,
            max_height=max_height,
        )
        LOGGER.info(
            "Rendered %s media: %sx%s -> %sx%s (limits %sx%s%s)",
            message.media_type,
            *source_size,
            *surface.get_size(),
            self._media_content_width(),
            self.theme.media_max_height,
            ", emoji fallback" if is_emoji_fallback else "",
        )
        self._media_surface_cache[cache_key] = surface
        return surface

    def _load_surface_from_url(self, url: str):
        try:
            return self._materialize_webp(self._fetch_webp_frames(url))
        except Exception as exc:
            LOGGER.warning("Unable to load media %s: %s", url, exc)
            return None

    def _fetch_webp_frames(self, url: str):
        parsed = urlparse(url.strip())
        if parsed.scheme in {"http", "https"}:
            self._validate_media_host(parsed.hostname)
            digest = hashlib.sha256(url.encode()).hexdigest()
            cache_path = self.media_cache_dir / f"{digest}.webp"
            if not cache_path.exists():
                response = httpx.get(url, timeout=8.0, follow_redirects=False)
                if response.is_redirect:
                    raise ValueError("media redirects are not allowed")
                response.raise_for_status()
                if len(response.content) > 10 * 1024 * 1024:
                    raise ValueError("media exceeds 10 MB")
                content_type = (
                    response.headers.get("content-type", "")
                    .split(";", 1)[0]
                    .strip()
                    .lower()
                )
                if content_type != "image/webp":
                    raise ValueError(f"unexpected media content type {content_type}")
                temporary = cache_path.with_suffix(".tmp")
                temporary.write_bytes(response.content)
                temporary.replace(cache_path)
                self._evict_media_cache(max_bytes=200 * 1024 * 1024)
            source = cache_path
        else:
            source = Path(url)
            if not source.is_file():
                raise ValueError("media path does not exist")

        if source.stat().st_size > 10 * 1024 * 1024:
            raise ValueError("media exceeds 10 MB")

        frames: list[tuple[bytes, tuple[int, int], int]] = []
        try:
            with Image.open(source) as image:
                if image.format != "WEBP":
                    raise ValueError("only WebP media is accepted")
                if image.width > 1280 or image.height > 1280:
                    raise ValueError("media dimensions exceed 1280x1280")
                for index, frame in enumerate(ImageSequence.Iterator(image)):
                    if index >= 150:
                        raise ValueError("animation exceeds 150 frames")
                    rgba = frame.convert("RGBA")
                    duration = max(20, int(frame.info.get("duration", 100)))
                    frames.append((rgba.tobytes(), rgba.size, duration))
        except UnidentifiedImageError as exc:
            raise ValueError("only WebP media is accepted") from exc
        if not frames:
            raise ValueError("WebP contains no frames")
        if sum(item[2] for item in frames) > 10_000:
            raise ValueError("animation exceeds 10 seconds")
        return frames

    def _materialize_webp(self, decoded):
        frames = [
            pygame.image.fromstring(raw, size, "RGBA").convert_alpha()
            for raw, size, _ in decoded
        ]
        durations = [duration for _, _, duration in decoded]
        if len(frames) == 1:
            return frames[0]
        return _AnimatedSurface(frames, durations, time.monotonic())

    def _validate_media_host(self, hostname: str | None) -> None:
        if not hostname:
            raise ValueError("media URL has no hostname")
        if not self.allowed_media_hosts:
            raise ValueError("no remote media hosts are configured")
        if hostname not in self.allowed_media_hosts:
            raise ValueError("media host is not allowed")
        try:
            address = ipaddress.ip_address(hostname)
        except ValueError:
            return
        if not address.is_global:
            raise ValueError("private or local media addresses are not allowed")

    def _evict_media_cache(self, *, max_bytes: int) -> None:
        files = sorted(
            (path for path in self.media_cache_dir.glob("*.webp") if path.is_file()),
            key=lambda path: path.stat().st_mtime,
        )
        total = sum(path.stat().st_size for path in files)
        for path in files:
            if total <= max_bytes:
                break
            size = path.stat().st_size
            path.unlink(missing_ok=True)
            total -= size

    def _media_target_size(
        self,
        surface,
        *,
        fill_width: bool = True,
        max_width: int = 0,
        max_height: int = 0,
    ):
        if not self._screen:
            return surface.get_size()
        max_w = self._media_content_width()
        max_h = self.theme.media_max_height
        if max_width:
            max_w = min(max_w, max_width)
        if max_height:
            max_h = min(max_h, max_height)
        scale = min(max_w / surface.get_width(), max_h / surface.get_height())
        if not fill_width:
            scale = min(1.0, scale)
        return (
            max(1, round(surface.get_width() * scale)),
            max(1, round(surface.get_height() * scale)),
        )

    def _media_content_width(self) -> int:
        return max(80, self.theme.chat_max_width - self.theme.frame_padding_x * 2)

    def _fit_media_surface(
        self,
        surface,
        *,
        fill_width: bool = True,
        max_width: int = 0,
        max_height: int = 0,
        target_size=None,
    ):
        if not pygame or not self._screen:
            return surface
        target_size = target_size or self._media_target_size(
            surface,
            fill_width=fill_width,
            max_width=max_width,
            max_height=max_height,
        )
        if surface.get_size() == target_size:
            return surface
        return pygame.transform.smoothscale(surface, target_size)

    def _compose_ticker_surface(self, scroll_speed_px: int):
        panel_w = self._resolve_ticker_panel_width()
        rendered_entries: list[_TickerEntry] = []
        for entry in self._ticker_active_entries:
            if entry.text_surface is None:
                entry.text_surface = self._render_text_surface(
                    f"{entry.message.display_name}: {entry.message.content}",
                    color=self.theme.ticker_text_color,
                    ticker=True,
                )
                if entry.text_surface is None:
                    continue
                entry.width = entry.text_surface.get_width()
            rendered_entries.append(entry)

        if not rendered_entries and not self.theme.ticker_always_visible:
            return None

        return self._build_ticker_panel(
            rendered_entries,
            panel_w=panel_w,
            scroll_speed_px=scroll_speed_px,
        )

    def _activate_ticker_entries(self) -> list[tuple[str, int]]:
        skipped: list[tuple[str, int]] = []
        panel_w = self._resolve_ticker_panel_width()
        next_offset_x = panel_w
        if self._ticker_active_entries:
            next_offset_x = max(
                panel_w,
                max(
                    entry.offset_x + entry.width + self.theme.ticker_padding_x
                    for entry in self._ticker_active_entries
                ),
            )
        while self._queue:
            queued = self._queue.popleft()
            if queued.message.media_type != "text":
                self._queued_ids.discard(queued.message.message_id)
                skipped.append((queued.message.message_id, 0))
                LOGGER.info(
                    "Skipping non-text message in crawling mode id=%s type=%s",
                    queued.message.message_id,
                    queued.message.media_type,
                )
                continue
            text_surface = self._render_text_surface(
                f"{queued.message.display_name}: {queued.message.content}",
                color=self.theme.ticker_text_color,
                ticker=True,
            )
            if text_surface is None:
                continue
            text_width = text_surface.get_width()
            self._ticker_active_entries.append(
                _TickerEntry(
                    message=queued.message,
                    visible_since=datetime.now(tz=UTC),
                    offset_x=next_offset_x,
                    width=text_width,
                    text_surface=text_surface,
                )
            )
            next_offset_x += text_width + self.theme.ticker_padding_x
        self._ticker_panel_width = panel_w
        return skipped

    def _drop_finished_ticker_entries(self) -> list[tuple[str, int]]:
        completed: list[tuple[str, int]] = []
        while self._ticker_active_entries:
            entry = self._ticker_active_entries[0]
            text_surface = entry.text_surface
            if text_surface is None:
                break
            if entry.offset_x + text_surface.get_width() >= 0:
                break
            removed = self._ticker_active_entries.popleft()
            self._queued_ids.discard(removed.message.message_id)
            age = (datetime.now(tz=UTC) - removed.visible_since).total_seconds()
            completed.append((removed.message.message_id, max(0, int(age))))
        if not self._ticker_active_entries:
            self._ticker_panel_width = 0
        return completed

    def clear(self) -> None:
        self._queue.clear()
        self._queued_ids.clear()
        self._ticker_active_entries.clear()
        self._ticker_panel_width = 0
        self._media_surface_cache.clear()
        for future in self._media_futures.values():
            future.cancel()
        self._media_futures.clear()
        for target in self._targets:
            target.fill((0, 0, 0))
            target.present()

    def skip_current(self, *, mode: str) -> tuple[str, int] | None:
        """Discard the currently visible item while preserving the remaining queue."""
        if mode == "crawling" and self._ticker_active_entries:
            removed = self._ticker_active_entries.popleft()
            self._queued_ids.discard(removed.message.message_id)
            if not self._ticker_active_entries:
                self._ticker_panel_width = 0
            return removed.message.message_id, 0
        if self._queue:
            removed = self._queue.popleft()
            self._queued_ids.discard(removed.message.message_id)
            return removed.message.message_id, 0
        return None

    def _render_overlay(self, mode: str, scroll_speed_px: int) -> None:
        if not pygame or not self._screen or not self._font:
            return
        if mode == "crawling":
            self._render_ticker(scroll_speed_px)
            return

        # Chat mode intentionally shows exactly one message at a time.
        if not self._queue:
            return
        self._render_chat_entry(self._queue[0])

    def _reload_font(self) -> None:
        self._font = None
        self._font_backend = None
        self._ticker_font = None
        self._ticker_font_backend = None
        self._ticker_line_height = self.theme.ticker_font_size or self.theme.font_size
        self._styled_font_cache.clear()
        if pygame is None:
            return
        try:
            self._font = pygame.font.Font(self.theme.font_name, self.theme.font_size)
            self._font_backend = "font"
            self._ticker_font = pygame.font.Font(
                self.theme.font_name,
                self.theme.ticker_font_size or self.theme.font_size,
            )
            self._ticker_font_backend = "font"
            self._ticker_line_height = max(
                self._ticker_line_height,
                self._ticker_font.get_linesize(),
            )
            return
        except Exception as exc:
            LOGGER.warning("pygame.font unavailable, falling back to freetype: %s", exc)

        try:
            freetype = pygame.freetype
            freetype.init()
            self._font = freetype.SysFont(None, self.theme.font_size)
            self._font_backend = "freetype"
            self._ticker_font = freetype.SysFont(
                None, self.theme.ticker_font_size or self.theme.font_size
            )
            self._ticker_font_backend = "freetype"
            self._ticker_line_height = max(
                self._ticker_line_height,
                self._ticker_font.get_sized_height(),
            )
        except Exception as exc:
            LOGGER.error("No usable pygame text backend available: %s", exc)

    def _reload_frame_assets(self) -> None:
        self._frame_assets = None
        self._ticker_frame_assets = None
        if not pygame:
            return
        chat_frame_configured = (
            self.theme.frame_top_image
            and self.theme.frame_middle_tile_image
            and self.theme.frame_bottom_image
        )
        if chat_frame_configured:
            try:
                top = pygame.image.load(
                    Path(self.theme.frame_top_image)
                ).convert_alpha()
                middle = pygame.image.load(
                    Path(self.theme.frame_middle_tile_image)
                ).convert_alpha()
                bottom = pygame.image.load(
                    Path(self.theme.frame_bottom_image)
                ).convert_alpha()
                self._frame_assets = (top, middle, bottom)
            except Exception as exc:
                LOGGER.warning(
                    "Unable to load frame assets, using color bubbles: %s",
                    exc,
                )
                self._frame_assets = None

        if not (
            self.theme.ticker_frame_top_image
            and self.theme.ticker_frame_middle_tile_image
            and self.theme.ticker_frame_bottom_image
        ):
            return
        try:
            top = pygame.image.load(
                Path(self.theme.ticker_frame_top_image)
            ).convert_alpha()
            middle = pygame.image.load(
                Path(self.theme.ticker_frame_middle_tile_image)
            ).convert_alpha()
            bottom = pygame.image.load(
                Path(self.theme.ticker_frame_bottom_image)
            ).convert_alpha()
            self._ticker_frame_assets = (top, middle, bottom)
        except Exception as exc:
            LOGGER.warning(
                "Unable to load ticker frame assets, using color ticker: %s",
                exc,
            )
            self._ticker_frame_assets = None

    def _render_text_surface(
        self,
        text: str,
        color=None,
        *,
        ticker: bool = False,
        emoji_size: int | None = None,
    ):
        if color is None:
            color = self.theme.text_color
        font = self._ticker_font if ticker else self._font
        backend = self._ticker_font_backend if ticker else self._font_backend
        size = self.theme.ticker_font_size if ticker else self.theme.font_size
        return self._render_inline_surface(
            text,
            color=color,
            font=font,
            backend=backend,
            emoji_size=emoji_size or size or self.theme.font_size,
        )

    def _sticker_emoji_size(self) -> int:
        if not self._screen:
            return 160
        return max(64, min(300, int(self._screen.get_height() * 0.18)))

    def _render_inline_surface(
        self,
        text: str,
        *,
        color,
        font,
        backend: str | None,
        emoji_size: int,
    ):
        if font is None or backend is None:
            return None
        surfaces: list[object] = []
        for value, is_emoji in self._emoji_assets.runs(text):
            if is_emoji:
                surfaces.append(self._emoji_surface(value, emoji_size))
                continue
            if not value:
                continue
            if backend == "font":
                surfaces.append(font.render(value, True, color))
            elif backend == "freetype":
                surface, _ = font.render(value, fgcolor=color)
                surfaces.append(surface)
        if not surfaces:
            return None
        if len(surfaces) == 1:
            return surfaces[0]
        width = sum(surface.get_width() for surface in surfaces)
        height = max(surface.get_height() for surface in surfaces)
        output = pygame.Surface((max(1, width), max(1, height)), pygame.SRCALPHA)
        x = 0
        for surface in surfaces:
            output.blit(surface, (x, height - surface.get_height()))
            x += surface.get_width()
        return output

    def _emoji_surface(self, cluster: str, size: int):
        key = (cluster, max(1, int(size)))
        cached = self._emoji_surface_cache.get(key)
        if cached is not None:
            return cached
        path = self._emoji_assets.path_for(cluster)
        if path is not None:
            try:
                source = pygame.image.load(path)
                surface = pygame.transform.smoothscale(source, (key[1], key[1]))
            except Exception as exc:
                LOGGER.warning("Unable to render emoji %s: %s", cluster, exc)
                surface = self._missing_emoji_surface(key[1])
        else:
            LOGGER.info("No bundled emoji asset for %s", cluster)
            surface = self._missing_emoji_surface(key[1])
        self._emoji_surface_cache[key] = surface
        return surface

    @staticmethod
    def _missing_emoji_surface(size: int):
        surface = pygame.Surface((size, size), pygame.SRCALPHA)
        inset = max(1, size // 8)
        pygame.draw.rect(
            surface,
            (150, 150, 150, 255),
            surface.get_rect().inflate(-inset * 2, -inset * 2),
            width=max(1, size // 12),
            border_radius=max(1, size // 8),
        )
        return surface

    def _to_luma_mask(self, surface):
        if not pygame:
            return surface
        # Keep the source alpha so fade animations stay frame-synchronous with
        # the normal program output.  Only the RGB channels become white,
        # turning every visible pixel into luma key material.
        luma = surface.copy()
        luma.fill((255, 255, 255), special_flags=pygame.BLEND_RGB_MAX)
        return luma

    def _render_chat_entry(self, entry: _RenderEntry) -> None:
        if not pygame or not self._screen:
            return

        line = f"{entry.message.display_name}: {entry.message.content}"
        text_surface = self._render_text_surface(line)
        if text_surface is None:
            return

        x = self.theme.message_x
        y = self.theme.message_y
        if self._frame_assets:
            bubble_surface = self._render_framed_bubble(
                text_surface=text_surface,
            )
        else:
            bubble_surface = self._render_color_bubble(text_surface=text_surface)
        bubble_surface = self._apply_bubble_scale(bubble_surface)
        if self._screen.luma_mode:
            bubble_surface = self._to_luma_mask(bubble_surface)
        bubble_x, bubble_y = self._resolve_position(
            x=x,
            y=y,
            bubble_w=bubble_surface.get_width(),
            bubble_h=bubble_surface.get_height(),
        )
        self._screen.blit(bubble_surface, (bubble_x, bubble_y))
        return

    def _render_ticker(self, scroll_speed_px: int) -> None:
        panel_surface = self._build_ticker_panel(
            self._ticker_active_entries,
            panel_w=self._resolve_ticker_panel_width(),
            scroll_speed_px=scroll_speed_px,
        )
        if panel_surface is None:
            return
        panel_surface = self._apply_scale(panel_surface, self.theme.ticker_scale)
        panel_x, panel_y = self._resolve_position(
            x=self.theme.ticker_x,
            y=self.theme.ticker_y,
            bubble_w=panel_surface.get_width(),
            bubble_h=panel_surface.get_height(),
        )
        if self._screen.luma_mode:
            panel_surface = self._to_luma_mask(panel_surface)
        else:
            shadow = self._build_ticker_shadow(panel_surface)
            if shadow is not None:
                shadow_surface, margin_x, margin_y = shadow
                self._screen.blit(
                    shadow_surface, (panel_x - margin_x, panel_y - margin_y)
                )
        self._screen.blit(panel_surface, (panel_x, panel_y))

    def _build_ticker_panel(
        self,
        entries: list[_TickerEntry] | deque[_TickerEntry],
        *,
        panel_w: int,
        scroll_speed_px: int,
    ):
        has_entries = any(entry.text_surface is not None for entry in entries)
        if not has_entries and not self.theme.ticker_always_visible:
            return None
        panel_h = self._ticker_line_height + self.theme.ticker_padding_y * 2
        frame_min_h = self._frame_minimum_height(self._ticker_frame_assets)
        panel_h = max(panel_h, frame_min_h)

        clip_mask = None
        if self._ticker_frame_assets:
            panel = self._build_framed_panel(
                width=panel_w,
                height=panel_h,
                frame_assets=self._ticker_frame_assets,
            )
        else:
            panel = pygame.Surface((panel_w, panel_h), flags=pygame.SRCALPHA)
            if self.theme.ticker_border_radius:
                clip_mask = pygame.Surface((panel_w, panel_h), flags=pygame.SRCALPHA)
                clip_mask.fill((0, 0, 0, 0))
                pygame.draw.rect(
                    clip_mask,
                    (255, 255, 255, 255),
                    clip_mask.get_rect(),
                    border_radius=min(
                        self.theme.ticker_border_radius, panel_w // 2, panel_h // 2
                    ),
                )
                panel.blit(clip_mask, (0, 0))
                panel.fill(
                    self.theme.ticker_color,
                    special_flags=pygame.BLEND_RGBA_MULT,
                )
            else:
                panel.fill(self.theme.ticker_color)

        # The backend value historically meant pixels per 60 Hz update. Scaling
        # preserves the visible crawling speed when production runs at 50 Hz.
        speed = max(0.0, float(scroll_speed_px)) * 60.0 / self.render_fps
        y_cursor = self.theme.ticker_padding_y
        for entry in entries:
            text_surface = entry.text_surface
            if text_surface is None:
                continue
            panel.blit(text_surface, (round(entry.offset_x), y_cursor))
            entry.offset_x -= speed
        if clip_mask is not None:
            panel.blit(clip_mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
        if not self._ticker_frame_assets and self.theme.ticker_border_width:
            pygame.draw.rect(
                panel,
                self.theme.ticker_border_color,
                panel.get_rect(),
                width=min(self.theme.ticker_border_width, panel_w // 2, panel_h // 2),
                border_radius=min(
                    self.theme.ticker_border_radius, panel_w // 2, panel_h // 2
                ),
            )
        return panel

    def _build_ticker_shadow(self, panel_surface):
        if self.theme.ticker_shadow_opacity <= 0 or self.theme.ticker_shadow_blur <= 0:
            return None
        scale = self.theme.ticker_scale
        blur = max(1, int(round(self.theme.ticker_shadow_blur * scale)))
        offset_x = int(round(self.theme.ticker_shadow_offset_x * scale))
        offset_y = int(round(self.theme.ticker_shadow_offset_y * scale))
        radius = max(0, int(round(self.theme.ticker_border_radius * scale)))
        margin_x = blur + abs(offset_x)
        margin_y = blur + abs(offset_y)
        shadow = pygame.Surface(
            (
                panel_surface.get_width() + margin_x * 2,
                panel_surface.get_height() + margin_y * 2,
            ),
            flags=pygame.SRCALPHA,
        )
        shadow_rect = pygame.Rect(
            margin_x + offset_x,
            margin_y + offset_y,
            panel_surface.get_width(),
            panel_surface.get_height(),
        )
        layers = min(16, blur)
        for layer in range(layers, 0, -1):
            spread = max(1, round(blur * layer / layers))
            alpha = max(1, round(255 * self.theme.ticker_shadow_opacity / (layer + 1)))
            expanded = shadow_rect.inflate(spread * 2, spread * 2)
            pygame.draw.rect(
                shadow,
                (*self.theme.ticker_shadow_color, alpha),
                expanded,
                border_radius=min(
                    radius + spread, expanded.width // 2, expanded.height // 2
                ),
            )
        return shadow, margin_x, margin_y

    def _render_color_bubble(self, *, text_surface):
        pad_x = 12
        pad_y = 8
        bubble_w = text_surface.get_width() + pad_x * 2
        bubble_h = text_surface.get_height() + pad_y * 2
        bubble_surface = pygame.Surface(
            (bubble_w, bubble_h),
            flags=pygame.SRCALPHA,
        )
        bubble_rect = pygame.Rect(0, 0, bubble_w, bubble_h)
        pygame.draw.rect(
            bubble_surface,
            self.theme.bubble_color,
            bubble_rect,
            border_radius=10,
        )
        bubble_surface.blit(text_surface, (pad_x, pad_y))
        return bubble_surface

    def _render_framed_bubble(self, *, text_surface):
        top, middle, bottom = self._frame_assets
        content_w = text_surface.get_width() + (self.theme.frame_padding_x * 2)
        content_h = text_surface.get_height() + (self.theme.frame_padding_y * 2)
        bubble_w = max(
            content_w,
            top.get_width(),
            middle.get_width(),
            bottom.get_width(),
        )
        min_middle_h = max(1, middle.get_height())
        middle_required_h = max(
            min_middle_h,
            content_h,
        )
        bubble_h = top.get_height() + middle_required_h + bottom.get_height()
        bubble_surface = pygame.Surface(
            (bubble_w, bubble_h),
            flags=pygame.SRCALPHA,
        )

        self._blit_scaled(
            target=bubble_surface,
            surface=top,
            x=0,
            y=0,
            width=bubble_w,
            height=top.get_height(),
        )
        self._tile_middle(
            target=bubble_surface,
            middle=middle,
            x=0,
            y=top.get_height(),
            width=bubble_w,
            height=middle_required_h,
        )
        self._blit_scaled(
            target=bubble_surface,
            surface=bottom,
            x=0,
            y=top.get_height() + middle_required_h,
            width=bubble_w,
            height=bottom.get_height(),
        )

        text_x = self.theme.frame_padding_x
        text_y = top.get_height() + self.theme.frame_padding_y
        bubble_surface.blit(text_surface, (text_x, text_y))
        return bubble_surface

    def _build_framed_panel(self, *, width: int, height: int, frame_assets):
        top, middle, bottom = frame_assets
        min_middle_h = max(1, middle.get_height())
        target_middle_h = max(
            min_middle_h,
            height - top.get_height() - bottom.get_height(),
        )
        total_h = top.get_height() + target_middle_h + bottom.get_height()
        panel = pygame.Surface((width, total_h), flags=pygame.SRCALPHA)
        self._blit_scaled(
            target=panel,
            surface=top,
            x=0,
            y=0,
            width=width,
            height=top.get_height(),
        )
        self._tile_middle(
            target=panel,
            middle=middle,
            x=0,
            y=top.get_height(),
            width=width,
            height=target_middle_h,
        )
        self._blit_scaled(
            target=panel,
            surface=bottom,
            x=0,
            y=top.get_height() + target_middle_h,
            width=width,
            height=bottom.get_height(),
        )
        return panel

    def _blit_scaled(
        self,
        *,
        target,
        surface,
        x: int,
        y: int,
        width: int,
        height: int,
    ) -> None:
        if surface.get_width() == width and surface.get_height() == height:
            target.blit(surface, (x, y))
            return
        scaled = pygame.transform.smoothscale(surface, (width, height))
        target.blit(scaled, (x, y))

    def _tile_middle(
        self,
        *,
        target,
        middle,
        x: int,
        y: int,
        width: int,
        height: int,
    ) -> None:
        if height <= 0:
            return
        tile_h = max(1, middle.get_height())
        y_cursor = y
        while y_cursor < y + height:
            remaining = (y + height) - y_cursor
            draw_h = min(tile_h, remaining)
            if draw_h == tile_h and middle.get_width() == width:
                tile = middle
            else:
                source = middle
                if draw_h != tile_h:
                    source = middle.subsurface((0, 0, middle.get_width(), draw_h))
                tile = pygame.transform.smoothscale(source, (width, draw_h))
            target.blit(tile, (x, y_cursor))
            y_cursor += draw_h

    def _apply_bubble_scale(self, bubble_surface):
        return self._apply_scale(bubble_surface, self.theme.bubble_scale)

    def _apply_scale(self, surface, scale: float):
        if abs(scale - 1.0) < 0.0001:
            return surface
        target_w = max(1, int(round(surface.get_width() * scale)))
        target_h = max(1, int(round(surface.get_height() * scale)))
        if target_w == surface.get_width() and target_h == surface.get_height():
            return surface
        return pygame.transform.smoothscale(surface, (target_w, target_h))

    def _resolve_panel_width(self, configured_width: int) -> int:
        screen_w = self._screen.get_width()
        if configured_width > 0:
            width = configured_width
        else:
            width = screen_w + configured_width
        return max(120, min(width, screen_w))

    def _resolve_ticker_panel_width(self) -> int:
        """Return the unscaled ticker width for its requested visible width."""
        visible_width = self._resolve_panel_width(self.theme.ticker_width)
        scale = max(0.01, self.theme.ticker_scale)
        return max(1, int(round(visible_width / scale)))

    def _frame_minimum_height(self, frame_assets) -> int:
        if not frame_assets:
            return 1
        top, middle, bottom = frame_assets
        return top.get_height() + max(1, middle.get_height()) + bottom.get_height()

    def _resolve_position(
        self,
        *,
        x: int,
        y: int,
        bubble_w: int,
        bubble_h: int,
    ) -> tuple[int, int]:
        screen_w = self._screen.get_width()
        screen_h = self._screen.get_height()

        # Non-negative coordinates are absolute from top/left.
        # Negative coordinates are offsets from right/bottom.
        resolved_x = x if x >= 0 else screen_w + x - bubble_w
        resolved_y = y if y >= 0 else screen_h + y - bubble_h

        # Keep bubble fully on-screen.
        resolved_x = max(0, min(resolved_x, max(0, screen_w - bubble_w)))
        resolved_y = max(0, min(resolved_y, max(0, screen_h - bubble_h)))
        return resolved_x, resolved_y
