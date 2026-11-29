from social_app import prompts


def test_every_active_prompt_version_has_a_file():
    for name, version in prompts.ACTIVE_VERSIONS.items():
        assert (prompts.PROMPTS_DIR / f"{name}.{version}.txt").is_file(), name


def test_load_returns_the_version_and_text():
    version, text = prompts.load("draft_month")
    assert version == "v1"
    assert "JSON only" in text
