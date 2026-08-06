import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path

LOGGER = logging.getLogger(__name__)
THEME_V3_FIELDS = {
    "schema_version",
    "theme",
    "compatibility",
    "display_profile",
    "assets",
    "canvas",
    "fonts",
    "chat",
    "ticker",
    "media",
    "luma",
    "rendering",
    "preview",
}
SUPPORTED_REQUIRED_FEATURES = {"segmented_vertical", "declarative_template"}
TEMPLATE_FIELDS = {"display_name", "content", "media", "sticker_emoji"}
MAX_TEMPLATE_ELEMENTS = 16


class ThemeValidationError(ValueError):
    pass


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
    margin_top: int = 0
    margin_right: int = 0
    margin_bottom: int = 0
    margin_left: int = 0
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
    ticker_font_size: int = 0
    ticker_border_color: tuple[int, int, int] = (0, 0, 0)
    ticker_border_width: int = 0
    ticker_border_radius: int = 0
    ticker_shadow_color: tuple[int, int, int] = (0, 0, 0)
    ticker_shadow_opacity: float = 0.0
    ticker_shadow_offset_x: int = 0
    ticker_shadow_offset_y: int = 0
    ticker_shadow_blur: int = 0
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
    ticker_always_visible: bool = False
    ticker_separator: str = "  •  "
    ticker_frame_top_image: str = ""
    ticker_frame_middle_tile_image: str = ""
    ticker_frame_bottom_image: str = ""
    chat_max_width: int = 700
    chat_max_visible_messages: int = 1
    chat_gap: int = 16
    media_max_height: int = 300
    chat_elements: tuple[ChatElement, ...] = ()
    fade_in_ms: int = 300
    fade_out_ms: int = 300
    luma_mode: str = "opaque-content"


def load_theme(theme_name: str, theme_dir: Path, *, font_size_override: int) -> Theme:
    default_path = _theme_path(theme_dir, "east-default")
    default_data = _read_theme(default_path)
    requested_path = _theme_path(theme_dir, theme_name)
    requested = _read_theme(requested_path) if requested_path.exists() else {}
    schema_version = _schema_major(requested.get("schema_version", 1))
    if schema_version == 3:
        return _load_v3_theme(
            requested,
            theme_path=requested_path,
            font_size_override=font_size_override,
        )
    if schema_version == 2:
        return _load_v2_theme(
            requested,
            theme_path=requested_path,
            font_size_override=font_size_override,
        )
    if requested and schema_version != 1:
        raise ThemeValidationError(f"Unsupported theme schema: {schema_version}")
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
            merged_message_position.get("y", -160), fallback=-160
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


def validate_v3_manifest(data: object, *, theme_path: Path | None = None) -> dict:
    if not isinstance(data, dict):
        raise ThemeValidationError("Theme manifest must be a JSON object")
    if _json_depth(data) > 16:
        raise ThemeValidationError("Theme manifest exceeds maximum JSON depth")
    if _schema_major(data.get("schema_version")) != 3:
        raise ThemeValidationError("Unsupported theme schema major version")
    missing = THEME_V3_FIELDS - data.keys()
    if missing:
        raise ThemeValidationError(
            f"Missing required theme sections: {sorted(missing)}"
        )
    theme_meta = _require_mapping(data, "theme")
    compatibility = _require_mapping(data, "compatibility")
    required_features = compatibility.get("required_features", [])
    if not isinstance(required_features, list) or not set(required_features) <= (
        SUPPORTED_REQUIRED_FEATURES
    ):
        raise ThemeValidationError("Theme requires unsupported features")
    display_profile = _require_mapping(data, "display_profile")
    if (
        int(display_profile.get("width", 0)),
        int(display_profile.get("height", 0)),
    ) != (
        1920,
        1080,
    ):
        raise ThemeValidationError("Theme display profile must be 1920x1080")
    rendering = _require_mapping(data, "rendering")
    supported_renderers = compatibility.get("supported_renderers", [])
    renderer_supported = str(rendering.get("renderer", "")) == "pygame" or (
        isinstance(supported_renderers, list) and "pygame" in supported_renderers
    )
    if not renderer_supported:
        raise ThemeValidationError("Theme requires an unsupported renderer")
    theme_id = str(theme_meta.get("id", ""))
    version = str(theme_meta.get("version", ""))
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", theme_id):
        raise ThemeValidationError("Invalid theme id")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.-]+)?", version):
        raise ThemeValidationError("Invalid theme version")
    assets = _require_mapping(data, "assets")
    filenames: set[str] = set()
    for asset_id, raw_asset in assets.items():
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", str(asset_id)):
            raise ThemeValidationError(f"Invalid asset id: {asset_id}")
        asset = raw_asset if isinstance(raw_asset, dict) else {}
        asset_type = str(asset.get("type", "image")).lower()
        if asset_type not in {"image", "font"}:
            raise ThemeValidationError(f"Unsupported asset type: {asset_id}")
        required = {"file", "format", "sha256"}
        if asset_type == "image":
            required |= {"width", "height", "alpha"}
        if required - asset.keys():
            raise ThemeValidationError(f"Incomplete asset declaration: {asset_id}")
        filename = str(asset["file"])
        _safe_relative_path(filename)
        if filename in filenames:
            raise ThemeValidationError("Asset filenames must be unique")
        filenames.add(filename)
        asset_format = str(asset["format"]).lower()
        allowed_formats = {"png", "webp"} if asset_type == "image" else {"ttf", "otf"}
        if asset_format not in allowed_formats:
            raise ThemeValidationError(f"Unsupported asset format: {asset_id}")
        if not re.fullmatch(r"[0-9a-fA-F]{64}", str(asset["sha256"])):
            raise ThemeValidationError(f"Invalid asset checksum: {asset_id}")
        if asset_type == "image" and not (
            1 <= int(asset["width"]) <= 4096 and 1 <= int(asset["height"]) <= 4096
        ):
            raise ThemeValidationError(f"Invalid asset dimensions: {asset_id}")
    chat = _require_mapping(data, "chat")
    frame = _mapping(_mapping(chat.get("background")).get("frame"))
    if frame.get("type") != "segmented_vertical":
        raise ThemeValidationError(
            "chat.background.frame.type must be segmented_vertical"
        )
    for part in ("top", "middle", "bottom"):
        asset_id = str(frame.get(part, ""))
        if asset_id not in assets or not bool(
            _mapping(assets[asset_id]).get("required", True)
        ):
            raise ThemeValidationError(f"Missing required frame asset: {part}")
    elements = _mapping(chat.get("template")).get("elements")
    if not isinstance(elements, list) or len(elements) > MAX_TEMPLATE_ELEMENTS:
        raise ThemeValidationError("Invalid number of template elements")
    for element in elements:
        if not isinstance(element, dict) or element.get("field") not in TEMPLATE_FIELDS:
            raise ThemeValidationError("Unsupported template field")
    ticker = _require_mapping(data, "ticker")
    if "always_visible" in ticker and not isinstance(ticker["always_visible"], bool):
        raise ThemeValidationError("ticker.always_visible must be a boolean")
    _validate_ticker_decoration(ticker)
    default_font = _mapping(_mapping(data["fonts"]).get("default"))
    font_asset = default_font.get("asset")
    if font_asset is not None:
        if not isinstance(font_asset, str) or font_asset not in assets:
            raise ThemeValidationError("Font must reference a declared asset")
        if _mapping(assets[font_asset]).get("type") != "font":
            raise ThemeValidationError("Font reference must point to a font asset")
    if theme_path is not None:
        for asset in assets.values():
            candidate = (theme_path.parent / str(asset["file"])).resolve()
            if not candidate.is_relative_to(theme_path.parent.resolve()):
                raise ThemeValidationError("Asset path escapes theme directory")
    return data


def _load_v3_theme(data: dict, *, theme_path: Path, font_size_override: int) -> Theme:
    validate_v3_manifest(data, theme_path=theme_path)
    assets = _mapping(data["assets"])
    normalized = dict(data)
    normalized["name"] = str(_mapping(data["theme"])["id"])
    normalized["chat"] = dict(_mapping(data["chat"]))
    background = dict(_mapping(normalized["chat"].get("background")))
    frame = dict(_mapping(background.get("frame")))
    for part in ("top", "middle", "bottom"):
        frame[part] = _mapping(assets[frame[part]])["file"]
    background["frame"] = frame
    normalized["chat"]["background"] = background
    fonts = dict(_mapping(data["fonts"]))
    default_font = dict(_mapping(fonts.get("default")))
    font_ref = str(
        default_font.get("asset", default_font.get("file", "freesansbold.ttf"))
    )
    if font_ref in assets:
        if _mapping(assets[font_ref]).get("type") != "font":
            raise ThemeValidationError("Font reference must point to a font asset")
        default_font["file"] = _mapping(assets[font_ref])["file"]
    elif font_ref != "freesansbold.ttf":
        raise ThemeValidationError("Font must reference a declared asset")
    fonts["default"] = default_font
    normalized["fonts"] = fonts
    return _load_v2_theme(
        normalized, theme_path=theme_path, font_size_override=font_size_override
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
    media = _mapping(data.get("media"))
    ticker = _mapping(data.get("ticker"))
    ticker_position = _mapping(ticker.get("position"))
    ticker_background = _mapping(ticker.get("background"))
    ticker_text = _mapping(ticker.get("text"))
    ticker_padding = _mapping(ticker.get("padding"))
    ticker_frame = _mapping(ticker_background.get("frame"))
    ticker_border = _mapping(ticker_background.get("border"))
    ticker_shadow = _mapping(ticker_background.get("shadow"))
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
            margins = _mapping(raw.get("margin"))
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
                    margin_top=_safe_padding(margins.get("top", 0), fallback=0),
                    margin_right=_safe_padding(margins.get("right", 0), fallback=0),
                    margin_bottom=_safe_padding(
                        margins.get("bottom", raw.get("margin_bottom", 0)), fallback=0
                    ),
                    margin_left=_safe_padding(margins.get("left", 0), fallback=0),
                    max_width=_safe_dimension(style.get("max_width", 0), fallback=0),
                    max_height=_safe_dimension(style.get("max_height", 0), fallback=0),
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
        ticker_font_size=_safe_font_size(
            int(ticker_text.get("font_size", default_size)), default_size
        ),
        ticker_border_color=_safe_rgb(ticker_border.get("color"), fallback=(0, 0, 0)),
        ticker_border_width=_safe_range(
            ticker_border.get("width", 0), fallback=0, minimum=0, maximum=32
        ),
        ticker_border_radius=_safe_range(
            ticker_border.get("radius", 0), fallback=0, minimum=0, maximum=200
        ),
        ticker_shadow_color=_safe_rgb(ticker_shadow.get("color"), fallback=(0, 0, 0)),
        ticker_shadow_opacity=_safe_opacity(ticker_shadow.get("opacity", 0)),
        ticker_shadow_offset_x=_safe_signed_range(
            ticker_shadow.get("offset_x", 0), fallback=0, limit=200
        ),
        ticker_shadow_offset_y=_safe_signed_range(
            ticker_shadow.get("offset_y", 0), fallback=0, limit=200
        ),
        ticker_shadow_blur=_safe_range(
            ticker_shadow.get("blur", 0), fallback=0, minimum=0, maximum=200
        ),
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
        ticker_always_visible=bool(ticker.get("always_visible", False)),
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
        media_max_height=_safe_range(
            media.get(
                "max_height",
                _mapping(styles.get("media")).get("max_height", 300),
            ),
            fallback=300,
            minimum=60,
            maximum=1080,
        ),
        chat_elements=tuple(elements),
        fade_in_ms=max(0, int(animation.get("fade_in_ms", 300))),
        fade_out_ms=max(0, int(animation.get("fade_out_ms", 300))),
        luma_mode=str(luma.get("mode", "opaque-content")),
    )


def _mapping(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _require_mapping(data: dict, key: str) -> dict:
    value = data.get(key)
    if not isinstance(value, dict):
        raise ThemeValidationError(f"Theme section {key} must be an object")
    return value


def _schema_major(value: object) -> int:
    try:
        return int(str(value).split(".", 1)[0])
    except (TypeError, ValueError):
        return -1


def _json_depth(value: object, depth: int = 0) -> int:
    if isinstance(value, dict):
        return max(
            (_json_depth(item, depth + 1) for item in value.values()), default=depth
        )
    if isinstance(value, list):
        return max((_json_depth(item, depth + 1) for item in value), default=depth)
    return depth


def _safe_relative_path(raw: str) -> Path:
    path = Path(raw)
    if (
        not raw
        or path.is_absolute()
        or ".." in path.parts
        or "." in path.parts
        or any(
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", part) for part in path.parts
        )
    ):
        raise ThemeValidationError(f"Unsafe asset path: {raw}")
    return path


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


def _safe_rgb(value: object, *, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        return fallback
    return _parse_rgb(value)


def _safe_range(value: object, *, fallback: int, minimum: int, maximum: int) -> int:
    if isinstance(value, bool):
        return fallback
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return fallback
    return max(minimum, min(parsed, maximum))


def _safe_signed_range(value: object, *, fallback: int, limit: int) -> int:
    return _safe_range(value, fallback=fallback, minimum=-limit, maximum=limit)


def _safe_opacity(value: object) -> float:
    if isinstance(value, bool):
        return 0.0
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(parsed, 1.0))


def _validate_ticker_decoration(ticker: dict) -> None:
    background = _mapping(ticker.get("background"))
    if "border" in background:
        border = background["border"]
        if not isinstance(border, dict):
            raise ThemeValidationError("ticker.background.border must be an object")
        _validate_color(border.get("color"), "ticker.background.border.color")
        _validate_integer(
            border.get("width"), "ticker.background.border.width", minimum=0, maximum=32
        )
        _validate_integer(
            border.get("radius"),
            "ticker.background.border.radius",
            minimum=0,
            maximum=200,
        )
    if "shadow" in background:
        shadow = background["shadow"]
        if not isinstance(shadow, dict):
            raise ThemeValidationError("ticker.background.shadow must be an object")
        _validate_color(shadow.get("color"), "ticker.background.shadow.color")
        _validate_number(
            shadow.get("opacity"),
            "ticker.background.shadow.opacity",
            minimum=0,
            maximum=1,
        )
        for key in ("offset_x", "offset_y"):
            _validate_integer(
                shadow.get(key),
                f"ticker.background.shadow.{key}",
                minimum=-200,
                maximum=200,
            )
        _validate_integer(
            shadow.get("blur"), "ticker.background.shadow.blur", minimum=0, maximum=200
        )


def _validate_color(value: object, label: str) -> None:
    if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise ThemeValidationError(f"Invalid {label}")


def _validate_integer(value: object, label: str, *, minimum: int, maximum: int) -> None:
    valid = (
        not isinstance(value, bool)
        and isinstance(value, int)
        and minimum <= value <= maximum
    )
    if not valid:
        raise ThemeValidationError(f"Invalid {label}")


def _validate_number(
    value: object,
    label: str,
    *,
    minimum: float,
    maximum: float,
) -> None:
    valid = (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and minimum <= value <= maximum
    )
    if not valid:
        raise ThemeValidationError(f"Invalid {label}")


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


def _safe_dimension(value: object, *, fallback: int) -> int:
    """Parse a theme surface dimension without applying the padding limit."""
    if isinstance(value, bool):
        return fallback
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return fallback
    return max(0, min(parsed, 1920))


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
