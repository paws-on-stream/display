import json
from pathlib import Path

from display_client.theme import load_theme


def test_load_theme_fallback_to_default(tmp_path):
    theme_dir = tmp_path / "themes"
    theme_dir.mkdir()
    (theme_dir / "east-default.json").write_text(
        json.dumps(
            {
                "name": "east-default",
                "background_color": "#000000",
                "bubble_color": "#111111",
                "text_color": "#ffffff",
                "accent_color": "#ff0000",
                "ticker_color": "#222222",
                "font_name": "freesansbold.ttf",
                "font_size": 24,
            }
        ),
        encoding="utf-8",
    )
    theme = load_theme("does-not-exist", theme_dir, font_size_override=30)
    assert theme.name == "east-default"
    assert theme.font_size == 30


def test_load_theme_override_specific_values(tmp_path):
    theme_dir = tmp_path / "themes"
    theme_dir.mkdir()
    (theme_dir / "east-default.json").write_text(
        json.dumps(
            {
                "name": "east-default",
                "background_color": "#000000",
                "bubble_color": "#111111",
                "text_color": "#ffffff",
                "accent_color": "#ff0000",
                "ticker_color": "#222222",
                "font_name": "freesansbold.ttf",
                "font_size": 24,
            }
        ),
        encoding="utf-8",
    )
    (theme_dir / "east-alt.json").write_text(
        json.dumps({"name": "east-alt", "text_color": "#ababab"}),
        encoding="utf-8",
    )
    theme = load_theme("east-alt", theme_dir, font_size_override=24)
    assert theme.name == "east-alt"
    assert theme.text_color == (171, 171, 171)


def test_load_theme_reads_frame_config(tmp_path):
    theme_dir = tmp_path / "themes"
    theme_dir.mkdir()
    (theme_dir / "east-default.json").write_text(
        json.dumps(
            {
                "name": "east-default",
                "background_color": "#000000",
                "bubble_color": "#111111",
                "text_color": "#ffffff",
                "accent_color": "#ff0000",
                "ticker_color": "#222222",
                "font_name": "freesansbold.ttf",
                "font_size": 24,
            }
        ),
        encoding="utf-8",
    )
    (theme_dir / "east-frame.json").write_text(
        json.dumps(
            {
                "name": "east-frame",
                "frame": {
                    "top_image": "assets/themes/east-frame/top.png",
                    "middle_tile_image": "assets/themes/east-frame/middle.png",
                    "bottom_image": "assets/themes/east-frame/bottom.png",
                    "padding_x": 24,
                    "padding_y": 18,
                },
            }
        ),
        encoding="utf-8",
    )
    theme = load_theme("east-frame", theme_dir, font_size_override=24)
    assert theme.frame_top_image.endswith("top.png")
    assert theme.frame_middle_tile_image.endswith("middle.png")
    assert theme.frame_bottom_image.endswith("bottom.png")
    assert theme.frame_padding_x == 24
    assert theme.frame_padding_y == 18


def test_load_theme_reads_message_position(tmp_path):
    theme_dir = tmp_path / "themes"
    theme_dir.mkdir()
    (theme_dir / "east-default.json").write_text(
        json.dumps(
            {
                "name": "east-default",
                "background_color": "#000000",
                "bubble_color": "#111111",
                "text_color": "#ffffff",
                "accent_color": "#ff0000",
                "ticker_color": "#222222",
                "font_name": "freesansbold.ttf",
                "font_size": 24,
                "message_position": {"x": 30, "y": -200},
            }
        ),
        encoding="utf-8",
    )
    (theme_dir / "east-pos.json").write_text(
        json.dumps({"name": "east-pos", "message_position": {"x": 120, "y": 220}}),
        encoding="utf-8",
    )
    theme = load_theme("east-pos", theme_dir, font_size_override=24)
    assert theme.message_x == 120
    assert theme.message_y == 220


def test_load_theme_reads_bubble_scale(tmp_path):
    theme_dir = tmp_path / "themes"
    theme_dir.mkdir()
    (theme_dir / "east-default.json").write_text(
        json.dumps(
            {
                "name": "east-default",
                "background_color": "#000000",
                "bubble_color": "#111111",
                "text_color": "#ffffff",
                "accent_color": "#ff0000",
                "ticker_color": "#222222",
                "font_name": "freesansbold.ttf",
                "font_size": 24,
                "bubble_scale": 1.0,
            }
        ),
        encoding="utf-8",
    )
    (theme_dir / "east-scale.json").write_text(
        json.dumps({"name": "east-scale", "bubble_scale": 1.35}),
        encoding="utf-8",
    )
    theme = load_theme("east-scale", theme_dir, font_size_override=24)
    assert theme.bubble_scale == 1.35


def test_load_theme_reads_ticker_section(tmp_path):
    theme_dir = tmp_path / "themes"
    theme_dir.mkdir()
    (theme_dir / "east-default.json").write_text(
        json.dumps(
            {
                "name": "east-default",
                "background_color": "#000000",
                "bubble_color": "#111111",
                "text_color": "#ffffff",
                "accent_color": "#ff0000",
                "ticker_color": "#222222",
                "font_name": "freesansbold.ttf",
                "font_size": 24,
            }
        ),
        encoding="utf-8",
    )
    (theme_dir / "east-ticker.json").write_text(
        json.dumps(
            {
                "name": "east-ticker",
                "ticker": {
                    "color": "#101820",
                    "text_color": "#ffcc00",
                    "width": -80,
                    "padding_x": 20,
                    "padding_y": 6,
                    "scale": 1.2,
                    "separator": " | ",
                    "position": {"x": 30, "y": -70},
                },
            }
        ),
        encoding="utf-8",
    )
    theme = load_theme("east-ticker", theme_dir, font_size_override=24)
    assert theme.ticker_width == -80
    assert theme.ticker_color == (16, 24, 32)
    assert theme.ticker_text_color == (255, 204, 0)
    assert theme.ticker_padding_x == 20
    assert theme.ticker_padding_y == 6
    assert theme.ticker_scale == 1.2
    assert theme.ticker_separator == " | "
    assert theme.ticker_x == 30
    assert theme.ticker_y == -70


def test_load_theme_v2_resolves_assets_and_template(tmp_path):
    theme_dir = tmp_path / "themes"
    folder = theme_dir / "east-default"
    folder.mkdir(parents=True)
    (folder / "theme.json").write_text(
        json.dumps(
            {
                "schema_version": 2,
                "name": "east-default",
                "canvas": {"background_color": "#010203"},
                "fonts": {"default": {"file": "font.ttf", "size": 24}},
                "chat": {
                    "max_visible_messages": 3,
                    "background": {
                        "frame": {
                            "top": "top.png",
                            "middle": "middle.png",
                            "bottom": "bottom.png",
                        }
                    },
                    "template": {
                        "elements": [
                            {"field": "display_name", "style": "name"},
                            {"field": "content", "style": "message"},
                        ]
                    },
                    "styles": {
                        "name": {"color": "#ff0000", "bold": True},
                        "message": {"color": "#ffffff", "wrap": True},
                    },
                },
                "luma": {"mode": "opaque-content"},
            }
        ),
        encoding="utf-8",
    )

    theme = load_theme("east-default", theme_dir, font_size_override=24)

    assert theme.background_color == (1, 2, 3)
    assert theme.chat_max_visible_messages == 3
    assert theme.frame_top_image == str(folder / "top.png")
    assert [element.field for element in theme.chat_elements] == [
        "display_name",
        "content",
    ]
    assert theme.luma_mode == "opaque-content"


def test_local_east13_defines_ticker_decoration():
    themes = Path(__file__).parents[1] / "assets" / "themes"

    theme = load_theme("east13", themes, font_size_override=24)

    assert theme.ticker_border_color == (56, 189, 248)
    assert theme.ticker_border_width == 2
    assert theme.ticker_border_radius == 19
    assert theme.ticker_shadow_opacity == 0.35
    assert theme.ticker_shadow_offset_y == 12
    assert theme.ticker_shadow_blur == 32
    assert theme.media_max_height == 400


def test_template_media_dimensions_are_not_limited_like_padding(tmp_path):
    theme_dir = tmp_path / "themes"
    folder = theme_dir / "east13"
    folder.mkdir(parents=True)
    source = Path(__file__).parents[1] / "assets" / "themes" / "east13" / "theme.json"
    manifest = json.loads(source.read_text(encoding="utf-8"))
    manifest["chat"]["styles"]["media"] = {
        "max_width": 810,
        "max_height": 800,
    }
    (folder / "theme.json").write_text(
        json.dumps(manifest),
        encoding="utf-8",
    )

    theme = load_theme("east13", theme_dir, font_size_override=24)

    media_element = next(
        element for element in theme.chat_elements if element.field == "media"
    )
    assert media_element.max_width == 810
    assert media_element.max_height == 800
