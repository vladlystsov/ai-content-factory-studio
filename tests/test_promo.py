from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from app.llm.client import LLMResult
from app.promo import service as promo_service
from tests.helpers import fake_client

FIXTURES = Path(__file__).parent / "fixtures"


def _login_and_project(client: Any, name: str = "M5 Promo") -> tuple[str, str]:
    login = client.post("/api/auth/local")
    assert login.status_code == 200, login.text
    created = client.post("/api/projects", json={"name": name})
    assert created.status_code == 201, created.text
    return login.json()["user"]["id"], created.json()["project"]["id"]


def _upload_audio(client: Any, project_id: str) -> dict[str, Any]:
    response = client.post(
        f"/api/projects/{project_id}/assets",
        files={"file": ("clicks.wav", (FIXTURES / "clicks.wav").read_bytes(), "audio/wav")},
    )
    assert response.status_code == 201, response.text
    return response.json()["asset"]


def _create_track(client: Any, project_id: str, audio_asset_id: str) -> dict[str, Any]:
    response = client.post(
        f"/api/projects/{project_id}/tracks",
        json={"asset_id": audio_asset_id, "title": "My Song", "artist": "ACF"},
    )
    assert response.status_code == 201, response.text
    return response.json()["track"]


def test_generate_and_get_promo_plan(tmp_path: Path) -> None:
    workspace = tmp_path / "w"
    with fake_client(workspace, jobs_inline=True) as (client, _oauth, _drive):
        user_id, project_id = _login_and_project(client)
        audio = _upload_audio(client, project_id)
        track = _create_track(client, project_id, audio["id"])
        track_id = track["id"]

        generated = client.post(f"/api/tracks/{track_id}/promo/generate", json={"platform": "reels"})
        assert generated.status_code == 200, generated.text
        body = generated.json()
        promo = body["promo"]
        assert promo["track_id"] == track_id
        assert promo["video_hook"]
        assert promo["post_caption"]
        assert promo["filming_idea"]
        assert len(promo["promo_strategy"]) == 3
        assert promo["moment_analysis"]["hook_line"]
        assert promo["validation"]["schema"] == "pass"

        fetched = client.get(f"/api/tracks/{track_id}/promo")
        assert fetched.status_code == 200, fetched.text
        assert fetched.json()["promo"] == promo

        plan_path = workspace / user_id / "projects" / project_id / "tracks" / track_id / "promo_plan.json"
        assert plan_path.is_file()
        meta_path = workspace / user_id / "projects" / project_id / "tracks" / track_id / "promo_meta.json"
        assert meta_path.is_file()
        assert body["meta"]["source"] == "deterministic"
        assert body["meta"]["provider"] == "deterministic"
        assert body["meta"]["model"] is None
        assert body["meta"]["skills"] == {}
        assert fetched.json()["meta"] == body["meta"]


def _llm_payload(skill: str, **overrides: Any) -> dict[str, Any]:
    if skill == "moment_analyst":
        payload: dict[str, Any] = {
            "section": "chorus",
            "mood": "dark",
            "mood_tags": ["dark", "night"],
            "energy": 0.11,
            "hook_line": "выдуманная строка",
            "why": "Секция с самым высоким средним уровнем энергии.",
            "confidence": 0.8,
        }
    elif skill == "promo_producer":
        payload = {
            "video_hook": "«Танцуй до рассвета»",
            "post_caption": (
                "Слушай новый трек до конца. Что скажешь?\n\n"
                "#music #newmusic #reels #shorts #pop"
            ),
            "filming_idea": "Сними крупный план лица в неоне и резкий зум на бит.",
            "promo_strategy": [
                "Выложи ролик с хуком в первые две секунды.",
                "Закрепи комментарий с вопросом о любимом моменте.",
                "Через сутки повтори с другим кадром и сравни удержание.",
            ],
        }
    else:
        payload = {"verdict": "pass", "score": 0.92, "issues": [], "rewrite_hint": ""}
    payload.update(overrides)
    return payload


def _skill_from_system(system: str) -> str:
    # Prefer explicit skill marker; fall back to plain name match.
    # Avoid raising AssertionError here: promo service catches Exception and
    # falls back to deterministic output, which makes failures noisy/flaky.
    for name in ("moment_analyst", "promo_producer", "plan_critic"):
        if f"Skill: {name}" in system:
            return name
    for name in ("moment_analyst", "promo_producer", "plan_critic"):
        if name in system:
            return name
    return "unknown" 


def test_generate_promo_llm_chaining(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def fake_generate(*, settings: Any, system: str, user: str) -> LLMResult:
        skill = _skill_from_system(system)
        calls.append(skill)
        if skill == "moment_analyst":
            assert "русском" in system
        payload = _llm_payload(skill)
        return LLMResult(
            text=json.dumps(payload, ensure_ascii=False),
            provider="ollama",
            model="test-model",
        )

    monkeypatch.setattr(promo_service, "generate_json", fake_generate)
    workspace = tmp_path / "w"
    with fake_client(
        workspace, jobs_inline=True, llm_provider="ollama", llm_model="test-model"
    ) as (client, _oauth, _drive):
        user_id, project_id = _login_and_project(client)
        audio = _upload_audio(client, project_id)
        track = _create_track(client, project_id, audio["id"])
        response = client.post(
            f"/api/tracks/{track['id']}/promo/generate", json={"platform": "reels"}
        )
        assert response.status_code == 200, response.text
        body = response.json()
        promo = body["promo"]
        assert calls == ["moment_analyst", "promo_producer", "plan_critic"]
        assert promo["video_hook"] == "Танцуй до рассвета"
        assert promo["moment_analysis"]["section"] == "chorus"
        # Deterministic pipeline keeps energy and replaces hallucinated hook lines.
        assert promo["moment_analysis"]["hook_line"] == "My Song"
        assert promo["moment_analysis"]["energy"] == pytest.approx(0.7)
        assert promo["validation"] == {"schema": "pass", "rules": "pass", "critic": "pass"}
        meta = body["meta"]
        assert meta["source"] == "ollama"
        assert meta["provider"] == "ollama"
        assert meta["model"] == "test-model"
        assert meta["skills"]["moment_analyst"]["source"] == "ollama"
        assert meta["skills"]["promo_producer"]["attempts"] == 1
        assert meta["skills"]["plan_critic"]["attempts"] == 1
        meta_path = (
            workspace / user_id / "projects" / project_id / "tracks" / track["id"] / "promo_meta.json"
        )
        assert meta_path.is_file()
        fetched = client.get(f"/api/tracks/{track['id']}/promo")
        assert fetched.status_code == 200
        assert fetched.json()["promo"] == promo
        assert fetched.json()["meta"] == meta


def test_generate_promo_critic_revision(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    producer_prompts: list[str] = []
    critic_calls = 0

    def fake_generate(*, settings: Any, system: str, user: str) -> LLMResult:
        nonlocal critic_calls
        skill = _skill_from_system(system)
        if skill == "promo_producer":
            producer_prompts.append(system)
            hook = "Танцуй до рассвета" if len(producer_prompts) == 1 else "Танцуй до утра"
            payload = _llm_payload(skill, video_hook=hook)
        elif skill == "plan_critic":
            critic_calls += 1
            if critic_calls == 1:
                payload = _llm_payload(
                    skill,
                    verdict="fail",
                    score=0.4,
                    issues=[
                        {
                            "field": "video_hook",
                            "severity": "block",
                            "message": "Хук слишком общий",
                        }
                    ],
                    rewrite_hint="Сделай хук короче и конкретнее",
                )
            else:
                payload = _llm_payload(skill)
        else:
            payload = _llm_payload(skill)
        return LLMResult(
            text=json.dumps(payload, ensure_ascii=False),
            provider="ollama",
            model="test-model",
        )

    monkeypatch.setattr(promo_service, "generate_json", fake_generate)
    workspace = tmp_path / "w"
    with fake_client(
        workspace, jobs_inline=True, llm_provider="ollama", llm_model="test-model"
    ) as (client, _oauth, _drive):
        _user_id, project_id = _login_and_project(client)
        audio = _upload_audio(client, project_id)
        track = _create_track(client, project_id, audio["id"])
        response = client.post(
            f"/api/tracks/{track['id']}/promo/generate", json={"platform": "tiktok"}
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["promo"]["video_hook"] == "Танцуй до утра"
        assert body["meta"]["source"] == "ollama"
        assert body["meta"]["skills"]["promo_producer"]["revisions"] == 1
        assert body["meta"]["skills"]["plan_critic"]["revisions"] == 1
        assert len(producer_prompts) == 2
        assert "Замечания критика" not in producer_prompts[0]
        assert "Сделай хук короче и конкретнее" in producer_prompts[1]


def test_generate_promo_llm_fallback_on_invalid_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    def fake_generate(*, settings: Any, system: str, user: str) -> LLMResult:
        calls.append(_skill_from_system(system))
        return LLMResult(text="not json at all", provider="ollama", model="test-model")

    monkeypatch.setattr(promo_service, "generate_json", fake_generate)
    workspace = tmp_path / "w"
    with fake_client(
        workspace, jobs_inline=True, llm_provider="ollama", llm_model="test-model"
    ) as (client, _oauth, _drive):
        _user_id, project_id = _login_and_project(client)
        audio = _upload_audio(client, project_id)
        track = _create_track(client, project_id, audio["id"])
        response = client.post(
            f"/api/tracks/{track['id']}/promo/generate", json={"platform": "reels"}
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["promo"]["validation"] == {
            "schema": "pass",
            "rules": "pass",
            "critic": "pass",
        }
        meta = body["meta"]
        assert meta["source"] == "deterministic"
        assert meta["model"] is None
        assert meta["skills"]["moment_analyst"]["source"] == "error"
        assert meta["skills"]["moment_analyst"]["attempts"] == 2
        assert meta["skills"]["promo_producer"]["source"] == "error"
        assert calls == ["moment_analyst", "moment_analyst", "promo_producer", "promo_producer"]
