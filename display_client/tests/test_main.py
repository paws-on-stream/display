import sys

from display_client.main import parse_args


def test_parse_args_defaults_to_config(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["display-client"])
    args = parse_args()
    assert args.luma_mode is None


def test_parse_args_can_disable_luma(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["display-client", "--no-luma-mode"])
    args = parse_args()
    assert args.luma_mode is False


def test_parse_args_can_enable_luma(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["display-client", "--luma-mode"])
    args = parse_args()
    assert args.luma_mode is True
