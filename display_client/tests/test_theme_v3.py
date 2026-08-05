import hashlib
import json
import shutil
from pathlib import Path

import httpx
import pygame
import pytest

from display_client.theme import ThemeValidationError, load_theme, validate_v3_manifest
from display_client.theme_manager import ThemePackageManager

THEMES = Path(__file__).parents[1] / "assets" / "themes"


def _font_payload() -> bytes:
    font_path = Path(pygame.__file__).parent / pygame.font.get_default_font()
    return font_path.read_bytes()


def _manifest() -> dict:
    source = THEMES / "east13"
    asset_specs = {
        "chat_top": ("chat-top.png", 640, 60),
        "chat_middle": ("chat-middle.png", 640, 40),
        "chat_bottom": ("chat-bottom.png", 640, 66),
    }
    assets = {}
    for asset_id, (filename, width, height) in asset_specs.items():
        payload = (source / filename).read_bytes()
        assets[asset_id] = {
            "file": filename,
            "format": "png",
            "width": width,
            "height": height,
            "alpha": True,
            "sha256": hashlib.sha256(payload).hexdigest(),
            "required": True,
        }
    return {
        "schema_version": "3.0",
        "theme": {"id": "east13", "version": "3.0.0"},
        "compatibility": {"renderer": "pygame"},
        "display_profile": {"width": 1920, "height": 1080, "fps": 50},
        "assets": assets,
        "canvas": {"background_color": "#333333"},
        "fonts": {"default": {"file": "freesansbold.ttf", "size": 24}},
        "chat": {
            "position": {"x": 40, "y": 40},
            "scale": 0.6,
            "max_width": 700,
            "max_visible_messages": 1,
            "gap_between_messages": 16,
            "background": {
                "color": "#a5f2fb",
                "frame": {
                    "type": "segmented_vertical",
                    "top": "chat_top",
                    "middle": "chat_middle",
                    "bottom": "chat_bottom",
                },
                "padding": {"x": 45, "y": 0},
            },
            "template": {
                "elements": [
                    {"field": "display_name", "style": "name", "margin_bottom": 4},
                    {"field": "content", "style": "message", "margin": {"bottom": 10}},
                    {"field": "media", "style": "media"},
                ]
            },
            "styles": {
                "name": {"color": "#7c5cff", "font_size": 26, "bold": True},
                "message": {"color": "#000000", "font_size": 24, "wrap": True},
                "media": {"alignment": "center", "max_width": 600, "max_height": 300},
            },
            "animation": {"fade_in_ms": 300, "fade_out_ms": 300},
        },
        "ticker": {
            "position": {"x": 40, "y": -120},
            "width": -80,
            "scale": 0.6,
            "always_visible": True,
            "background": {
                "color": "#1f2b3a",
                "border": {"color": "#38bdf8", "width": 2, "radius": 19},
                "shadow": {
                    "color": "#000000",
                    "opacity": 0.35,
                    "offset_x": 0,
                    "offset_y": 12,
                    "blur": 32,
                },
            },
            "text": {"color": "#ffffff", "font_size": 24},
            "padding": {"x": 45, "y": 8},
        },
        "media": {"max_width": 600, "max_height": 300},
        "luma": {"mode": "opaque-content"},
        "rendering": {"renderer": "pygame"},
        "preview": {"best_effort": True},
    }


def _write_package(folder: Path, manifest: dict) -> None:
    folder.mkdir(parents=True)
    (folder / "theme.json").write_text(json.dumps(manifest))
    for asset in manifest["assets"].values():
        if asset.get("type", "image") == "image":
            shutil.copy(THEMES / "east13" / asset["file"], folder / asset["file"])
        else:
            (folder / asset["file"]).write_bytes(b"\x00\x01\x00\x00font-data")


def test_east_v3_matches_essential_v2_layout(tmp_path):
    package = tmp_path / "east13"
    _write_package(package, _manifest())
    v2 = load_theme("east13", THEMES, font_size_override=24)
    v3 = load_theme("east13", tmp_path, font_size_override=24)
    assert (v3.background_color, v3.message_x, v3.message_y, v3.bubble_scale) == (
        v2.background_color,
        v2.message_x,
        v2.message_y,
        v2.bubble_scale,
    )
    assert [item.field for item in v3.chat_elements] == [
        "display_name",
        "content",
        "media",
    ]
    assert [item.margin_bottom for item in v3.chat_elements] == [4, 10, 0]
    assert Path(v3.frame_middle_tile_image).name == "chat-middle.png"
    assert v3.ticker_always_visible is True
    assert v3.ticker_border_radius == 19
    assert v3.ticker_shadow_blur == 32


def test_v3_rejects_unknown_template_field_and_traversal():
    manifest = _manifest()
    manifest["chat"]["template"]["elements"][0]["field"] = "python"
    with pytest.raises(ThemeValidationError):
        validate_v3_manifest(manifest)


def test_v3_loads_a_declared_font_asset(tmp_path):
    manifest = _manifest()
    font_payload = _font_payload()
    manifest["assets"]["open_sans_bold"] = {
        "type": "font",
        "file": "OpenSans-Bold.ttf",
        "format": "ttf",
        "sha256": hashlib.sha256(font_payload).hexdigest(),
    }
    manifest["fonts"]["default"] = {"asset": "open_sans_bold", "size": 24}
    _write_package(tmp_path / "east13", manifest)

    theme = load_theme("east13", tmp_path, font_size_override=24)

    assert Path(theme.font_name).name == "OpenSans-Bold.ttf"


def test_v3_rejects_image_as_a_font_asset():
    manifest = _manifest()
    manifest["fonts"]["default"] = {"asset": "chat_top", "size": 24}

    with pytest.raises(ThemeValidationError, match="font asset"):
        validate_v3_manifest(manifest)


def test_font_download_requires_matching_mime_type_and_signature(tmp_path):
    manifest = _manifest()
    font_payload = _font_payload()
    manifest["assets"]["open_sans_bold"] = {
        "type": "font",
        "file": "OpenSans-Bold.ttf",
        "format": "ttf",
        "sha256": hashlib.sha256(font_payload).hexdigest(),
    }
    manifest["fonts"]["default"] = {"asset": "open_sans_bold", "size": 24}

    def handler(request: httpx.Request):
        if request.url.path.endswith("theme.json"):
            return httpx.Response(
                200,
                json=manifest,
                headers={"Content-Type": "application/json"},
            )
        filename = request.url.path.rsplit("/", 1)[-1]
        if filename == "OpenSans-Bold.ttf":
            return httpx.Response(
                200,
                content=font_payload,
                headers={"Content-Type": "font/ttf"},
            )
        return httpx.Response(
            200,
            content=(THEMES / "east13" / filename).read_bytes(),
            headers={"Content-Type": "image/png"},
        )

    manager = ThemePackageManager(
        local_theme_dir=THEMES,
        cache_dir=tmp_path,
        allowed_hosts=("themes.example",),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    theme = manager.resolve(
        theme_id="east13",
        version="3.0.0",
        manifest_url="https://themes.example/east13/theme.json",
    )

    assert Path(theme.font_name).name == "OpenSans-Bold.ttf"


def test_font_asset_rejects_wrong_mime_type_or_signature(tmp_path):
    manager = ThemePackageManager(local_theme_dir=THEMES, cache_dir=tmp_path)
    payload = _font_payload()
    asset = {
        "type": "font",
        "file": "OpenSans-Bold.ttf",
        "format": "ttf",
        "sha256": hashlib.sha256(payload).hexdigest(),
    }

    with pytest.raises(ThemeValidationError, match="Content-Type"):
        manager._verify_asset(payload, asset, "application/octet-stream")
    invalid_payload = b"not-a-font"
    invalid_asset = asset | {
        "sha256": hashlib.sha256(invalid_payload).hexdigest(),
    }
    with pytest.raises(ThemeValidationError, match="signature"):
        manager._verify_asset(invalid_payload, invalid_asset, "font/ttf")


def test_v3_rejects_non_boolean_ticker_visibility():
    manifest = _manifest()
    manifest["ticker"]["always_visible"] = "true"

    with pytest.raises(ThemeValidationError, match="always_visible"):
        validate_v3_manifest(manifest)
    manifest = _manifest()
    manifest["assets"]["chat_top"]["file"] = "../chat-top.png"
    with pytest.raises(ThemeValidationError):
        validate_v3_manifest(manifest)


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("border", "color"), "blue"),
        (("border", "width"), 33),
        (("border", "radius"), -1),
        (("shadow", "opacity"), 1.1),
        (("shadow", "offset_y"), 201),
        (("shadow", "blur"), -1),
    ],
)
def test_v3_rejects_invalid_ticker_decoration(path, value):
    manifest = _manifest()
    section, key = path
    manifest["ticker"]["background"][section][key] = value

    with pytest.raises(ThemeValidationError, match="ticker.background"):
        validate_v3_manifest(manifest)


def test_v3_accepts_pygame_advertised_by_compatibility():
    manifest = _manifest()
    del manifest["rendering"]["renderer"]
    manifest["compatibility"] = {"supported_renderers": ["pygame", "web-preview"]}

    assert validate_v3_manifest(manifest) is manifest


def test_v3_uses_its_ticker_text_font_size(tmp_path):
    manifest = _manifest()
    manifest["ticker"]["text"]["font_size"] = 40
    package = tmp_path / "east13"
    _write_package(package, manifest)

    theme = load_theme("east13", tmp_path, font_size_override=24)

    assert theme.ticker_font_size == 40


def test_download_activates_only_complete_verified_package(tmp_path):
    manifest = _manifest()
    source = THEMES / "east13"

    def handler(request: httpx.Request):
        if request.url.path.endswith("theme.json"):
            return httpx.Response(
                200, json=manifest, headers={"Content-Type": "application/json"}
            )
        filename = request.url.path.rsplit("/", 1)[-1]
        return httpx.Response(
            200,
            content=(source / filename).read_bytes(),
            headers={"Content-Type": "image/png"},
        )

    manager = ThemePackageManager(
        local_theme_dir=THEMES,
        cache_dir=tmp_path,
        allowed_hosts=("themes.example",),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    theme = manager.resolve(
        theme_id="east13",
        version="3.0.0",
        manifest_url="https://themes.example/east13/theme.json",
    )
    assert theme.name == "east13"
    assert json.loads((tmp_path / "east13" / "current.json").read_text()) == {
        "version": "3.0.0"
    }


def test_download_uses_declared_asset_urls(tmp_path):
    manifest = _manifest()
    for asset_id, asset in manifest["assets"].items():
        asset["url"] = f"https://themes.example/assets/{asset_id}/"
    source = THEMES / "east13"

    def handler(request: httpx.Request):
        if request.url.path == "/east13/theme.json":
            return httpx.Response(
                200, json=manifest, headers={"Content-Type": "application/json"}
            )
        asset_id = request.url.path.rstrip("/").rsplit("/", 1)[-1]
        filename = manifest["assets"][asset_id]["file"]
        return httpx.Response(
            200,
            content=(source / filename).read_bytes(),
            headers={"Content-Type": "image/png"},
        )

    manager = ThemePackageManager(
        local_theme_dir=THEMES,
        cache_dir=tmp_path,
        allowed_hosts=("themes.example",),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    theme = manager.resolve(
        theme_id="east13",
        version="3.0.0",
        manifest_url="https://themes.example/east13/theme.json",
    )

    assert theme.name == "east13"


def test_bad_checksum_does_not_replace_active_and_corrupt_cache_falls_back(tmp_path):
    package = tmp_path / "east13" / "3.0.0"
    manifest = _manifest()
    _write_package(package, manifest)
    (tmp_path / "east13" / "current.json").write_text('{"version":"3.0.0"}')
    (package / "chat-top.png").write_bytes(b"corrupt")
    manager = ThemePackageManager(local_theme_dir=THEMES, cache_dir=tmp_path)
    theme = manager.resolve(theme_id="east13")
    assert theme.name == "east13"
    assert Path(theme.frame_top_image).parent == THEMES / "east13"


def test_incomplete_download_keeps_previous_active_version(tmp_path):
    old = tmp_path / "east13" / "3.0.0"
    old_manifest = _manifest()
    _write_package(old, old_manifest)
    pointer = tmp_path / "east13" / "current.json"
    pointer.write_text('{"version":"3.0.0"}')
    new_manifest = _manifest()
    new_manifest["theme"]["version"] = "3.1.0"

    def handler(request: httpx.Request):
        if request.url.path.endswith("theme.json"):
            return httpx.Response(
                200,
                json=new_manifest,
                headers={"Content-Type": "application/json"},
            )
        if request.url.path.endswith("chat-middle.png"):
            raise httpx.ConnectError("interrupted", request=request)
        filename = request.url.path.rsplit("/", 1)[-1]
        return httpx.Response(
            200,
            content=(THEMES / "east13" / filename).read_bytes(),
            headers={"Content-Type": "image/png"},
        )

    manager = ThemePackageManager(
        local_theme_dir=THEMES,
        cache_dir=tmp_path,
        allowed_hosts=("themes.example",),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    theme = manager.resolve(
        theme_id="east13",
        version="3.1.0",
        manifest_url="https://themes.example/east13/theme.json",
    )
    assert theme.name == "east13"
    assert json.loads(pointer.read_text()) == {"version": "3.0.0"}
    assert not (tmp_path / "east13" / "3.1.0").exists()


def test_missing_required_frame_asset_is_rejected():
    manifest = _manifest()
    del manifest["assets"]["chat_bottom"]
    with pytest.raises(ThemeValidationError):
        validate_v3_manifest(manifest)
