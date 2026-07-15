import json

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
