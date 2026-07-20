from display_client.config import load_config


def test_load_config_defaults_to_luma_enabled(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("LUMA_MODE", raising=False)
    cfg = load_config()
    assert cfg.luma_mode is True
