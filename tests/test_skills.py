from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "skills"
EXPECTED = {
    "moment_analyst",
    "lyrics_fragment_picker",
    "promo_producer",
    "plan_critic",
    "video_critic",
}


def test_all_expected_skills_present() -> None:
    found = {p.name for p in SKILLS.iterdir() if p.is_dir()}
    assert found >= EXPECTED


@pytest.mark.parametrize("skill", sorted(EXPECTED))
def test_skill_artifacts_are_valid(skill: str) -> None:
    folder = SKILLS / skill
    assert (folder / "SKILL.md").is_file()
    assert (folder / "SKILL.md").read_text(encoding="utf-8").strip()

    schema = json.loads((folder / "schema.json").read_text(encoding="utf-8"))
    assert schema["type"] == "object"
    assert schema["required"]
    assert schema["additionalProperties"] is False

    examples = json.loads((folder / "examples.json").read_text(encoding="utf-8"))
    assert isinstance(examples, list) and examples
    for example in examples:
        assert "input" in example and "output" in example
        for field in schema["required"]:
            assert field in example["output"], f"{skill}: missing {field} in example output"
