import hashlib
import json
import logging
import os
import re
import shutil
import uuid
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx
from PIL import Image

from display_client.theme import (
    Theme,
    ThemeValidationError,
    load_theme,
    validate_v3_manifest,
)

LOGGER = logging.getLogger(__name__)
MAX_MANIFEST_BYTES = 256 * 1024
MAX_ASSET_BYTES = 10 * 1024 * 1024
MAX_THEME_BYTES = 32 * 1024 * 1024


class ThemePackageManager:
    def __init__(
        self,
        *,
        local_theme_dir: Path,
        cache_dir: Path,
        allowed_hosts: tuple[str, ...] = (),
        request_headers: dict[str, str] | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.local_theme_dir = local_theme_dir
        self.cache_dir = cache_dir
        self.allowed_hosts = tuple(host.lower() for host in allowed_hosts)
        self.request_headers = dict(request_headers or {})
        self._owns_client = client is None
        self.client = client or httpx.Client(timeout=10, follow_redirects=False)

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def invalidate(self, theme_id: str, version: str = "") -> None:
        """Discard a cached package so an operator-initiated push is fetched."""
        theme_root = self.cache_dir / theme_id
        target = theme_root / version if version else theme_root
        shutil.rmtree(target, ignore_errors=True)
        if version and (theme_root / "current.json").exists():
            (theme_root / "current.json").unlink(missing_ok=True)

    def resolve(
        self,
        *,
        theme_id: str,
        version: str = "",
        manifest_url: str = "",
        font_size_override: int = 24,
    ) -> Theme:
        if manifest_url and version:
            try:
                path = self.install(
                    theme_id=theme_id, version=version, manifest_url=manifest_url
                )
                return load_theme(
                    path.parent.name,
                    path.parent.parent,
                    font_size_override=font_size_override,
                )
            except (OSError, ValueError, httpx.HTTPError, ThemeValidationError) as exc:
                LOGGER.warning(
                    "Central theme %s %s rejected: %s", theme_id, version, exc
                )
        cached = self._load_cached(theme_id, font_size_override)
        if cached is not None:
            return cached
        for fallback in ("east13", "east-default"):
            try:
                return load_theme(
                    fallback,
                    self.local_theme_dir,
                    font_size_override=font_size_override,
                )
            except (OSError, ValueError, ThemeValidationError) as exc:
                LOGGER.warning("Local fallback theme %s failed: %s", fallback, exc)
        raise ThemeValidationError("No valid central, cached, or local theme available")

    def install(self, *, theme_id: str, version: str, manifest_url: str) -> Path:
        self._validate_identity(theme_id, version)
        self._validate_url(manifest_url)
        manifest_bytes, content_type = self._download(manifest_url, MAX_MANIFEST_BYTES)
        if "json" not in content_type.lower():
            raise ThemeValidationError("Theme manifest has invalid Content-Type")
        try:
            manifest = json.loads(manifest_bytes)
        except json.JSONDecodeError as exc:
            raise ThemeValidationError("Invalid theme manifest JSON") from exc
        validate_v3_manifest(manifest)
        metadata = manifest["theme"]
        if metadata["id"] != theme_id or metadata["version"] != version:
            raise ThemeValidationError(
                "Requested theme identity does not match manifest"
            )

        theme_root = self.cache_dir / theme_id
        theme_root.mkdir(parents=True, exist_ok=True)
        final_dir = theme_root / version
        if final_dir.exists():
            self._validate_package(final_dir, manifest)
            self._activate(theme_root, version)
            return final_dir / "theme.json"
        staging = theme_root / f".{version}.partial-{uuid.uuid4().hex}"
        staging.mkdir()
        try:
            (staging / "theme.json").write_bytes(manifest_bytes)
            total = 0
            for asset in manifest["assets"].values():
                filename = str(asset["file"])
                asset_url = str(asset.get("url", "")).strip() or urljoin(
                    manifest_url, filename
                )
                self._validate_url(asset_url)
                payload, asset_type = self._download(asset_url, MAX_ASSET_BYTES)
                total += len(payload)
                if total > MAX_THEME_BYTES:
                    raise ThemeValidationError("Theme exceeds total asset size limit")
                self._verify_asset(payload, asset, asset_type)
                target = staging / filename
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(payload)
            load_theme(staging.name, theme_root, font_size_override=24)
            os.replace(staging, final_dir)
            self._activate(theme_root, version)
            return final_dir / "theme.json"
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise

    def _load_cached(self, theme_id: str, font_size: int) -> Theme | None:
        try:
            self._validate_theme_id(theme_id)
            pointer = json.loads(
                (self.cache_dir / theme_id / "current.json").read_text()
            )
            version = str(pointer["version"])
            self._validate_version(version)
            package_dir = self.cache_dir / theme_id / version
            manifest = json.loads((package_dir / "theme.json").read_text())
            validate_v3_manifest(manifest, theme_path=package_dir / "theme.json")
            self._validate_package(package_dir, manifest)
            return load_theme(
                version, self.cache_dir / theme_id, font_size_override=font_size
            )
        except (
            OSError,
            KeyError,
            ValueError,
            json.JSONDecodeError,
            ThemeValidationError,
        ):
            return None

    def _validate_package(self, package_dir: Path, manifest: dict) -> None:
        for asset in manifest["assets"].values():
            filename = str(asset["file"])
            payload = (package_dir / filename).read_bytes()
            self._verify_asset(payload, asset, None)

    def _activate(self, theme_root: Path, version: str) -> None:
        pointer = theme_root / "current.json"
        temporary = theme_root / f".current-{uuid.uuid4().hex}.json"
        temporary.write_text(json.dumps({"version": version}), encoding="utf-8")
        os.replace(temporary, pointer)
        state_path = self.cache_dir / "state.json"
        try:
            state = json.loads(state_path.read_text())
            if not isinstance(state, dict):
                state = {}
        except (OSError, json.JSONDecodeError):
            state = {}
        state[theme_root.name] = version
        state_tmp = self.cache_dir / f".state-{uuid.uuid4().hex}.json"
        state_tmp.write_text(json.dumps(state), encoding="utf-8")
        os.replace(state_tmp, self.cache_dir / "state.json")

    def _download(self, url: str, limit: int) -> tuple[bytes, str]:
        headers = self.request_headers | {
            "Accept": (
                "application/json,image/png,image/webp,font/ttf,font/otf,"
                "application/font-sfnt"
            )
        }
        with self.client.stream("GET", url, headers=headers) as response:
            response.raise_for_status()
            if response.is_redirect:
                raise ThemeValidationError("Theme redirects are not allowed")
            declared_size = response.headers.get("Content-Length")
            if declared_size and int(declared_size) > limit:
                raise ThemeValidationError("Theme download exceeds size limit")
            chunks: list[bytes] = []
            downloaded = 0
            for chunk in response.iter_bytes():
                downloaded += len(chunk)
                if downloaded > limit:
                    raise ThemeValidationError("Theme download exceeds size limit")
                chunks.append(chunk)
            return b"".join(chunks), response.headers.get("Content-Type", "")

    def _verify_asset(
        self, payload: bytes, asset: dict, content_type: str | None
    ) -> None:
        expected_format = str(asset["format"]).lower()
        asset_type = str(asset.get("type", "image")).lower()
        expected_types = {
            "png": {"image/png"},
            "webp": {"image/webp"},
            "ttf": {"font/ttf", "application/font-sfnt", "application/x-font-ttf"},
            "otf": {"font/otf", "application/font-sfnt", "application/x-font-opentype"},
        }
        received_type = (
            content_type.split(";", 1)[0].lower() if content_type is not None else ""
        )
        if content_type is not None and received_type not in expected_types.get(
            expected_format, set()
        ):
            raise ThemeValidationError("Theme asset has invalid Content-Type")
        if hashlib.sha256(payload).hexdigest() != str(asset["sha256"]).lower():
            raise ThemeValidationError("Theme asset checksum mismatch")
        if asset_type == "font":
            self._verify_font(payload, expected_format)
            return
        from io import BytesIO

        try:
            with Image.open(BytesIO(payload)) as image:
                image.load()
                if image.format.lower() != expected_format:
                    raise ThemeValidationError(
                        "Theme asset signature does not match format"
                    )
                if image.size != (int(asset["width"]), int(asset["height"])):
                    raise ThemeValidationError("Theme asset dimensions mismatch")
                has_alpha = image.mode in {"RGBA", "LA"} or "transparency" in image.info
                if has_alpha != bool(asset["alpha"]):
                    raise ThemeValidationError("Theme asset alpha metadata mismatch")
        except (OSError, ValueError) as exc:
            raise ThemeValidationError("Theme asset is not a valid image") from exc

    @staticmethod
    def _verify_font(payload: bytes, expected_format: str) -> None:
        """Check a font signature and parse it before activating the package."""
        signature = payload[:4]
        valid = (
            (expected_format == "ttf" and signature == b"\x00\x01\x00\x00")
            or (expected_format == "otf" and signature == b"OTTO")
        )
        if not valid:
            raise ThemeValidationError("Theme font signature does not match format")
        from io import BytesIO

        try:
            import pygame

            if not pygame.font.get_init():
                pygame.font.init()
            pygame.font.Font(BytesIO(payload), 12)
        except Exception as exc:
            raise ThemeValidationError("Theme font cannot be loaded by pygame") from exc

    def _validate_url(self, url: str) -> None:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ThemeValidationError("Invalid theme URL")
        if not self.allowed_hosts or parsed.hostname.lower() not in self.allowed_hosts:
            raise ThemeValidationError("Theme host is not allowed")

    @staticmethod
    def _validate_theme_id(value: str) -> None:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", value):
            raise ThemeValidationError("Invalid theme id")

    @staticmethod
    def _validate_version(value: str) -> None:
        if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.-]+)?", value):
            raise ThemeValidationError("Invalid theme version")

    def _validate_identity(self, theme_id: str, version: str) -> None:
        self._validate_theme_id(theme_id)
        self._validate_version(version)
