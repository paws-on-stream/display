import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True)
class Theme:
    name: str
    background_color: tuple[int, int, int]
    bubble_color: tuple[int, int, int]
    text_color: tuple[int, int, int]
    accent_color: tuple[int, int, int]
    ticker_color: tuple[int, int, int]
    font_name: str
    font_size: int


def load_theme(theme_name: str, theme_dir: Path, *, font_size_override: int) -> Theme:
    default_data = _read_theme(theme_dir / "east-default.json")
    requested_path = theme_dir / f"{theme_name}.json"
    requested = _read_theme(requested_path) if requested_path.exists() else {}
    merged = default_data | requested
    merged["font_size"] = _safe_font_size(
        font_size_override,
        merged.get("font_size", 24),
    )
    return Theme(
        name=str(merged.get("name", "east-default")),
        background_color=_parse_rgb(merged.get("background_color", "#000000")),
        bubble_color=_parse_rgb(merged.get("bubble_color", "#16213e")),
        text_color=_parse_rgb(merged.get("text_color", "#e0e0e0")),
        accent_color=_parse_rgb(merged.get("accent_color", "#e94560")),
        ticker_color=_parse_rgb(merged.get("ticker_color", "#0f3460")),
        font_name=str(merged.get("font_name", "freesansbold.ttf")),
        font_size=int(merged.get("font_size", 24)),
    )


def _read_theme(path: Path) -> dict:
    with path.open(encoding="utf-8") as fp:
        return json.load(fp)


def _parse_rgb(value: str) -> tuple[int, int, int]:
    hex_color = value.strip().lstrip("#")
    if len(hex_color) != 6:
        return (0, 0, 0)
    return tuple(int(hex_color[i : i + 2], 16) for i in (0, 2, 4))


def _safe_font_size(override: int, fallback: int) -> int:
    if 10 <= override <= 96:
        return override
    return max(10, min(96, fallback))
