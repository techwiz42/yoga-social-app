from pathlib import Path

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "prompts"

# The version of each prompt in use. Changing a prompt means adding a new file and bumping this.
ACTIVE_VERSIONS = {
    "summarize_class_set": "v1",
    "rank_class_sets": "v1",
    "summarize_scanned_set": "v1",
    "compose_class_post": "v2",
    "learn_tone": "v1",
    "learn_images": "v1",
    "compose_text_post": "v1",
}


def load(name: str) -> tuple[str, str]:
    version = ACTIVE_VERSIONS[name]
    path = PROMPTS_DIR / f"{name}.{version}.txt"
    return version, path.read_text(encoding="utf-8")
