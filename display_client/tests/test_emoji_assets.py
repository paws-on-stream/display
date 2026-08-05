from display_client.emoji_assets import EmojiAssets


def test_emoji_assets_resolve_single_emoji_and_flag():
    assets = EmojiAssets()

    assert assets.path_for("🐾").name == "1f43e.png"
    assert assets.path_for("🇩🇪").name == "1f1e9-1f1ea.png"


def test_emoji_assets_resolve_variation_selector_and_zwj_sequences():
    assets = EmojiAssets()

    assert assets.path_for("❤️").name == "2764.png"
    assert assets.path_for("🏳️‍🌈").name == "1f3f3-fe0f-200d-1f308.png"


def test_emoji_assets_split_text_into_text_and_emoji_runs():
    assert EmojiAssets.runs("Hallo 🐾!") == [
        ("Hallo ", False),
        ("🐾", True),
        ("!", False),
    ]
