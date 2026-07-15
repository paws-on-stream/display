from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime

from display_client.theme import Theme
from display_client.types import DisplayMessage

try:
    import pygame
except ImportError:  # pragma: no cover - handled in runtime only
    pygame = None


@dataclass(slots=True)
class _RenderEntry:
    message: DisplayMessage
    visible_since: datetime


class DisplayRenderer:
    def __init__(self, *, theme: Theme, dev_mode: bool = False):
        self.theme = theme
        self.dev_mode = dev_mode
        self._queue: deque[_RenderEntry] = deque()
        self._screen = None
        self._font = None

    def start(self) -> None:
        if pygame is None:
            return
        pygame.init()
        if self.dev_mode:
            self._screen = pygame.display.set_mode((1280, 720))
        else:
            self._screen = pygame.display.set_mode((1920, 1080), pygame.FULLSCREEN)
        self._font = pygame.font.Font(self.theme.font_name, self.theme.font_size)

    def stop(self) -> None:
        if pygame is not None:
            pygame.quit()

    def set_theme(self, theme: Theme) -> None:
        self.theme = theme
        if pygame and self._font:
            self._font = pygame.font.Font(self.theme.font_name, self.theme.font_size)

    def enqueue_messages(self, messages: list[DisplayMessage]) -> None:
        now = datetime.now(tz=UTC)
        for message in messages:
            self._queue.append(_RenderEntry(message=message, visible_since=now))
        while len(self._queue) > 20:
            self._queue.popleft()

    def update(self, *, duration_sec: int, mode: str) -> list[str]:
        now = datetime.now(tz=UTC)
        displayed_ids: list[str] = []

        while self._queue:
            age = (now - self._queue[0].visible_since).total_seconds()
            if age < duration_sec:
                break
            displayed_ids.append(self._queue[0].message.message_id)
            self._queue.popleft()

        if pygame and self._screen:
            self._screen.fill(self.theme.background_color)
            self._render_overlay(mode)
            pygame.display.flip()

        return displayed_ids

    def clear(self) -> None:
        self._queue.clear()
        if pygame and self._screen:
            self._screen.fill((0, 0, 0))
            pygame.display.flip()

    def _render_overlay(self, mode: str) -> None:
        if not pygame or not self._screen or not self._font:
            return
        if mode == "crawling":
            text = "  •  ".join(
                f"{entry.message.display_name}: {entry.message.content}"
                for entry in list(self._queue)[-5:]
            )
            if text:
                surface = self._font.render(text, True, self.theme.text_color)
                self._screen.blit(surface, (20, self._screen.get_height() - 60))
            return

        visible = list(self._queue)[-4:]
        y = self._screen.get_height() - 80
        for entry in reversed(visible):
            line = f"{entry.message.display_name}: {entry.message.content}"
            surface = self._font.render(line, True, self.theme.text_color)
            y -= 40
            self._screen.blit(surface, (20, y))
