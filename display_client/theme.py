import json
import logging
from dataclasses import dataclass
from pathlib import Path

LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class ChatElement:
    field: str
    color: tuple[int, int, int]
    font_size: int
    bold: bool = False
    italic: bool = False
    alignment: str = "left"
    wrap: bool = False
    line_spacing: int = 4
    margin_bottom: int = 0
    max_width: int = 0
    max_height: int = 0


@dataclass(slots=True)
class Theme:
    name: str
    background_color: tuple[int, int, int]
    bubble_color: tuple[int, int, int]
    text_color: tuple[int, int, int]
    accent_color: tuple[int, int, int]
    ticker_color: tuple[int, int, int]
    ticker_text_color: tuple[int, int, int]
    font_name: str
    font_size: int
    frame_top_image: str = ""
    frame_middle_tile_image: str = ""
    frame_bottom_image: str = ""
    frame_padding_x: int = 16
    frame_padding_y: int = 10
    message_x: int = 20
    message_y: int = -160
    bubble_scale: float = 1.0
    ticker_x: int = 20
    ticker_y: int = -80
    ticker_width: int = -40
    ticker_padding_x: int = 24
    ticker_padding_y: int = 12
    ticker_scale: float = 1.0
    ticker_separator: str = "  •  "
    ticker_frame_top_image: str = ""
    ticker_frame_middle_tile_image: str = ""
    ticker_frame_bottom_image: str = ""
    chat_max_width: int = 700
    chat_max_visible_messages: int = 1
    chat_gap: int = 16
    chat_elements: tuple[ChatElement, ...] = ()
    fade_in_ms: int = 300
    fade_out_ms: int = 300
    luma_mode: str = "opaque-content"


def load_theme(theme_name: str, theme_dir: Path, *, font_size_override: int) -> Theme:
    default_path = _theme_path(theme_dir, "east-default")
    default_data = _read_theme(default_path)
    requested_path = _theme_path(theme_dir, theme_name)
    requested = _read_theme(requested_path) if requested_path.exists() else {}
    if int(requested.get("schema_version", 1)) >= 2:
        return _load_v2_theme(
            requested,
            theme_path=requested_path,
            font_size_override=font_size_override,
        )
    if not requested and int(default_data.get("schema_version", 1)) >= 2:
        return _load_v2_theme(
            default_data,
            theme_path=default_path,
            font_size_override=font_size_override,
        )
    merged = default_data | requested
    merged_frame = _merge_frame(default_data, requested)
    merged_message_position = _merge_message_position(default_data, requested)
    merged_ticker = _merge_ticker(default_data, requested)
    merged_ticker_position = _merge_ticker_position(default_data, requested)
    merged_ticker_frame = _merge_ticker_frame(default_data, requested)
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
        ticker_color=_parse_rgb(
            merged_ticker.get("color", merged.get("ticker_color", "#0f3460"))
        ),
        ticker_text_color=_parse_rgb(
            merged_ticker.get("text_color", merged.get("text_color", "#e0e0e0"))
        ),
        font_name=str(merged.get("font_name", "freesansbold.ttf")),
        font_size=int(merged.get("font_size", 24)),
        frame_top_image=str(merged_frame.get("top_image", "")),
        frame_middle_tile_image=str(merged_frame.get("middle_tile_image", "")),
        frame_bottom_image=str(merged_frame.get("bottom_image", "")),
        frame_padding_x=_safe_padding(merged_frame.get("padding_x", 16), fallback=16),
        frame_padding_y=_safe_padding(merged_frame.get("padding_y", 10), fallback=10),
        message_x=_safe_coordinate(merged_message_position.get("x", 20), fallback=20),
        message_y=_safe_coordinate(
            merged_message_position.get("y", -160),
            fallback=-160,
        ),
        bubble_scale=_safe_scale(merged.get("bubble_scale", 1.0), fallback=1.0),
        ticker_x=_safe_coordinate(merged_ticker_position.get("x", 20), fallback=20),
        ticker_y=_safe_coordinate(merged_ticker_position.get("y", -80), fallback=-80),
        ticker_width=_safe_coordinate(merged_ticker.get("width", -40), fallback=-40),
        ticker_padding_x=_safe_padding(merged_ticker.get("padding_x", 24), fallback=24),
        ticker_padding_y=_safe_padding(merged_ticker.get("padding_y", 12), fallback=12),
        ticker_scale=_safe_scale(merged_ticker.get("scale", 1.0), fallback=1.0),
        ticker_separator=str(merged_ticker.get("separator", "  •  ")),
        ticker_frame_top_image=str(merged_ticker_frame.get("top_image", "")),
        ticker_frame_middle_tile_image=str(
            merged_ticker_frame.get("middle_tile_image", "")
        ),
        ticker_frame_bottom_image=str(merged_ticker_frame.get("bottom_image", "")),
    )


def _theme_path(theme_dir: Path, theme_name: str) -> Path:
    folder_path = theme_dir / theme_name / "theme.json"
    if folder_path.exists():
        return folder_path
    return theme_dir / f"{theme_name}.json"


def _load_v2_theme(data: dict, *, theme_path: Path, font_size_override: int) -> Theme:
    base_dir = theme_path.parent
    canvas = _mapping(data.get("canvas"))
    fonts = _mapping(data.get("fonts"))
    default_font = _mapping(fonts.get("default"))
    chat = _mapping(data.get("chat"))
    chat_position = _mapping(chat.get("position"))
    chat_background = _mapping(chat.get("background"))
    chat_frame = _mapping(chat_background.get("frame"))
    chat_padding = _mapping(chat_background.get("padding"))
    template = _mapping(chat.get("template"))
    styles = _mapping(chat.get("styles"))
    animation = _mapping(chat.get("animation"))
    ticker = _mapping(data.get("ticker"))
    ticker_position = _mapping(ticker.get("position"))
    ticker_background = _mapping(ticker.get("background"))
    ticker_text = _mapping(ticker.get("text"))
    ticker_padding = _mapping(ticker.get("padding"))
    ticker_frame = _mapping(ticker_background.get("frame"))
    luma = _mapping(data.get("luma"))
    default_size = _safe_font_size(
        font_size_override,
        int(default_font.get("size", 24)),
    )
    default_text_color = _parse_rgb(str(chat.get("text_color", "#e0e0e0")))
    elements: list[ChatElement] = []
    raw_elements = template.get("elements", [])
    if isinstance(raw_elements, list):
        for raw in raw_elements:
            if not isinstance(raw, dict):
                continue
            field = str(raw.get("field", ""))
            if field not in {"display_name", "content", "media", "sticker_emoji"}:
                LOGGER.warning("Ignoring unsupported chat template field %s", field)
                continue
            style = _mapping(styles.get(str(raw.get("style", ""))))
            elements.append(
                ChatElement(
                    field=field,
                    color=_parse_rgb(str(style.get("color", "#e0e0e0"))),
                    font_size=_safe_font_size(
                        int(style.get("font_size", default_size)), default_size
                    ),
                    bold=bool(style.get("bold", False)),
                    italic=bool(style.get("italic", False)),
                    alignment=_alignment(style.get("alignment", chat.get("alignment"))),
                    wrap=bool(style.get("wrap", field == "content")),
                    line_spacing=_safe_padding(
                        style.get("line_spacing", 4),
                        fallback=4,
                    ),
                    margin_bottom=_safe_padding(
                        raw.get("margin_bottom", 0), fallback=0
                    ),
                    max_width=_safe_padding(style.get("max_width", 0), fallback=0),
                    max_height=_safe_padding(style.get("max_height", 0), fallback=0),
                )
            )
    if not elements:
        elements = [
            ChatElement("display_name", (233, 69, 96), default_size, bold=True),
            ChatElement("content", default_text_color, default_size, wrap=True),
            ChatElement("media", default_text_color, default_size, alignment="center"),
        ]

    return Theme(
        name=str(data.get("name", theme_path.parent.name)),
        background_color=_parse_rgb(str(canvas.get("background_color", "#000000"))),
        bubble_color=_parse_rgb(str(chat_background.get("color", "#16213e"))),
        text_color=default_text_color,
        accent_color=next(
            (e.color for e in elements if e.field == "display_name"), (233, 69, 96)
        ),
        ticker_color=_parse_rgb(str(ticker_background.get("color", "#0f3460"))),
        ticker_text_color=_parse_rgb(str(ticker_text.get("color", "#ffffff"))),
        font_name=_asset_path(base_dir, default_font.get("file", "freesansbold.ttf")),
        font_size=default_size,
        frame_top_image=_asset_path(base_dir, chat_frame.get("top", "")),
        frame_middle_tile_image=_asset_path(base_dir, chat_frame.get("middle", "")),
        frame_bottom_image=_asset_path(base_dir, chat_frame.get("bottom", "")),
        frame_padding_x=_safe_padding(chat_padding.get("x", 16), fallback=16),
        frame_padding_y=_safe_padding(chat_padding.get("y", 10), fallback=10),
        message_x=_safe_coordinate(chat_position.get("x", 20), fallback=20),
        message_y=_safe_coordinate(chat_position.get("y", -160), fallback=-160),
        bubble_scale=_safe_scale(chat.get("scale", 1.0), fallback=1.0),
        ticker_x=_safe_coordinate(ticker_position.get("x", 20), fallback=20),
        ticker_y=_safe_coordinate(ticker_position.get("y", -80), fallback=-80),
        ticker_width=_safe_coordinate(ticker.get("width", -40), fallback=-40),
        ticker_padding_x=_safe_padding(ticker_padding.get("x", 24), fallback=24),
        ticker_padding_y=_safe_padding(ticker_padding.get("y", 12), fallback=12),
        ticker_scale=_safe_scale(ticker.get("scale", 1.0), fallback=1.0),
        ticker_separator=str(ticker.get("separator", "  •  ")),
        ticker_frame_top_image=_asset_path(base_dir, ticker_frame.get("top", "")),
        ticker_frame_middle_tile_image=_asset_path(
            base_dir, ticker_frame.get("middle", "")
        ),
        ticker_frame_bottom_image=_asset_path(base_dir, ticker_frame.get("bottom", "")),
        chat_max_width=max(120, int(chat.get("max_width", 700))),
        chat_max_visible_messages=max(
            1, min(4, int(chat.get("max_visible_messages", 1)))
        ),
        chat_gap=_safe_padding(chat.get("gap_between_messages", 16), fallback=16),
        chat_elements=tuple(elements),
        fade_in_ms=max(0, int(animation.get("fade_in_ms", 300))),
        fade_out_ms=max(0, int(animation.get("fade_out_ms", 300))),
        luma_mode=str(luma.get("mode", "opaque-content")),
    )


def _mapping(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _asset_path(base_dir: Path, value: object) -> str:
    raw = str(value or "")
    if not raw or raw == "freesansbold.ttf":
        return raw
    return str(base_dir / raw)


def _alignment(value: object) -> str:
    parsed = str(value or "left").lower()
    return parsed if parsed in {"left", "center", "right"} else "left"


def _read_theme(path: Path) -> dict:
    try:
        with path.open(encoding="utf-8") as fp:
            data = json.load(fp)
        if isinstance(data, dict):
            return data
        LOGGER.warning("Theme file %s does not contain a JSON object.", path)
        return {}
    except (OSError, json.JSONDecodeError) as exc:
        LOGGER.warning("Unable to read theme file %s: %s", path, exc)
        return {}


def _parse_rgb(value: str) -> tuple[int, int, int]:
    hex_color = value.strip().lstrip("#")
    if len(hex_color) != 6:
        return (0, 0, 0)
    return tuple(int(hex_color[i : i + 2], 16) for i in (0, 2, 4))


def _safe_font_size(override: int, fallback: int) -> int:
    if 10 <= override <= 96:
        return override
    return max(10, min(96, fallback))


def _safe_padding(value: object, *, fallback: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return fallback
    return max(0, min(parsed, 200))


def _merge_frame(default_data: dict, requested_data: dict) -> dict:
    default_frame = default_data.get("frame")
    requested_frame = requested_data.get("frame")
    if isinstance(default_frame, dict) and isinstance(requested_frame, dict):
        return default_frame | requested_frame
    if isinstance(requested_frame, dict):
        return requested_frame
    if isinstance(default_frame, dict):
        return default_frame
    return {}


def _merge_message_position(default_data: dict, requested_data: dict) -> dict:
    default_position = default_data.get("message_position")
    requested_position = requested_data.get("message_position")
    if isinstance(default_position, dict) and isinstance(requested_position, dict):
        return default_position | requested_position
    if isinstance(requested_position, dict):
        return requested_position
    if isinstance(default_position, dict):
        return default_position
    return {}


def _merge_ticker(default_data: dict, requested_data: dict) -> dict:
    default_ticker = default_data.get("ticker")
    requested_ticker = requested_data.get("ticker")
    if isinstance(default_ticker, dict) and isinstance(requested_ticker, dict):
        return default_ticker | requested_ticker
    if isinstance(requested_ticker, dict):
        return requested_ticker
    if isinstance(default_ticker, dict):
        return default_ticker
    return {}


def _merge_ticker_position(default_data: dict, requested_data: dict) -> dict:
    default_ticker = _merge_ticker(default_data, {})
    requested_ticker = _merge_ticker({}, requested_data)
    default_position = default_ticker.get("position")
    requested_position = requested_ticker.get("position")
    if isinstance(default_position, dict) and isinstance(requested_position, dict):
        return default_position | requested_position
    if isinstance(requested_position, dict):
        return requested_position
    if isinstance(default_position, dict):
        return default_position
    return {}


def _merge_ticker_frame(default_data: dict, requested_data: dict) -> dict:
    default_ticker = _merge_ticker(default_data, {})
    requested_ticker = _merge_ticker({}, requested_data)
    default_frame = default_ticker.get("frame")
    requested_frame = requested_ticker.get("frame")
    if isinstance(default_frame, dict) and isinstance(requested_frame, dict):
        return default_frame | requested_frame
    if isinstance(requested_frame, dict):
        return requested_frame
    if isinstance(default_frame, dict):
        return default_frame
    return {}


def _safe_coordinate(value: object, *, fallback: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return fallback
    return max(-5000, min(parsed, 5000))


def _safe_scale(value: object, *, fallback: float) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return fallback
    return max(0.25, min(parsed, 4.0))
