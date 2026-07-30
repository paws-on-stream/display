import json
import os
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(__file__).parents[2]


def test_release_builder_contains_runtime_and_fallback_theme(tmp_path):
    environment = os.environ | {
        "OUTPUT_DIR": str(tmp_path),
        "SKIP_WHEELS": "true",
        "SOURCE_DATE_EPOCH": "1700000000",
    }
    subprocess.run(
        ["bash", str(ROOT / "scripts/build_release.sh"), "test-1.0.0"],
        cwd=ROOT,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
    )
    archive = tmp_path / "paws-display-test-1.0.0-linux-aarch64.tar.gz"
    checksum = archive.with_suffix(archive.suffix + ".sha256")
    assert archive.is_file()
    assert checksum.is_file()
    with tarfile.open(archive) as package:
        names = set(package.getnames())
        assert "paws-display-test-1.0.0/display_client/main.py" in names
        assert "paws-display-test-1.0.0/east-display-x.service" in names
        assert "paws-display-test-1.0.0/configure-x-display.sh" in names
        assert (
            "paws-display-test-1.0.0/display_client/assets/themes/east13/theme.json"
            in names
        )
        metadata = json.load(
            package.extractfile("paws-display-test-1.0.0/RELEASE.json")
        )
    assert metadata["version"] == "test-1.0.0"
    assert metadata["architecture"] == "aarch64"


def test_installer_has_valid_shell_syntax():
    subprocess.run(
        ["bash", "-n", str(ROOT / "install/install.sh")],
        check=True,
    )
