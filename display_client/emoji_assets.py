"""Offline Twemoji asset lookup for the Pygame renderer."""

from __future__ import annotations

from pathlib import Path

import emoji


class EmojiAssets:
    """Resolve Unicode emoji clusters to locally bundled Twemoji PNG files."""

    def __init__(self, asset_dir: Path | None = None) -> None:
        self.asset_dir = asset_dir or (
            Path(__file__).parent / "assets" / "twemoji" / "72x72"
        )

    @staticmethod
    def runs(text: str) -> list[tuple[str, bool]]:
        """Split text into ordinary and emoji runs without losing Unicode data."""
        matches = emoji.emoji_list(text)
        if not matches:
            return [(text, False)] if text else []
        result: list[tuple[str, bool]] = []
        cursor = 0
        for match in matches:
            start, end = match["match_start"], match["match_end"]
            if start > cursor:
                result.append((text[cursor:start], False))
            result.append((match["emoji"], True))
            cursor = end
        if cursor < len(text):
            result.append((text[cursor:], False))
        return result

    def path_for(self, cluster: str) -> Path | None:
        for filename in self._filename_candidates(cluster):
            path = self.asset_dir / filename
            if path.is_file():
                return path
        return None

    @staticmethod
    def _filename_candidates(cluster: str) -> tuple[str, ...]:
        codepoints = tuple(ord(char) for char in cluster)
        full = "-".join(f"{point:x}" for point in codepoints) + ".png"
        without_vs16 = (
            "-".join(f"{point:x}" for point in codepoints if point != 0xFE0F) + ".png"
        )
        return (full,) if full == without_vs16 else (full, without_vs16)
