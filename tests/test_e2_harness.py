from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from app.config import Settings

FIXTURES = Path(__file__).parent / "fixtures"
SCRIPT = Path(__file__).parent.parent / "scripts" / "evaluate_genre_mood.py"


def _load_harness() -> ModuleType:
    spec = importlib.util.spec_from_file_location("evaluate_genre_mood", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_evaluate_dataset_smoke_fixture(tmp_path: Path) -> None:
    harness: Any = _load_harness()
    settings = Settings(workspace_root=tmp_path / "ws", env="test")

    report = harness.evaluate_dataset(
        FIXTURES / "e2_smoke.json", classifier_name="heuristic", settings=settings
    )

    assert report["schema_version"] == 1
    assert report["dataset"]["tracks_total"] == 1
    assert report["dataset"]["tracks_evaluated"] == 1
    assert report["classifier"]["requested"] == "heuristic"
    assert report["classifier"]["genre_model"] == "heuristic-v1"
    metrics = report["metrics"]
    assert metrics["genre"]["count"] == 1
    assert metrics["genre"]["top1_accuracy"] == 0.0
    assert metrics["genre"]["top3_accuracy"] == 1.0
    assert 0.0 <= metrics["genre"]["ece"] <= 1.0
    assert 0.0 <= metrics["genre"]["macro_f1"] <= 1.0
    assert metrics["mood"]["top1_accuracy"] == 1.0
    assert metrics["mood"]["macro_precision"] == 1.0
    assert metrics["mood"]["macro_recall"] == 1.0
    assert 0.0 <= metrics["mood"]["ece"] <= 1.0
    assert metrics["latency_ms"]["mean"] > 0
    assert metrics["latency_ms"]["p50"] >= 0
    prediction = report["predictions"][0]
    assert prediction["truth"] == {"genre": "electronic", "mood": "energetic"}
    assert prediction["correct_top3_genre"] is True
    assert prediction["correct_mood"] is True
    assert prediction["prediction"]["genre_top3"][0] == prediction["prediction"]["genre"]


def test_evaluate_dataset_cli_writes_output(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    harness: Any = _load_harness()
    dataset = tmp_path / "dataset.json"
    dataset.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "name": "two-tracks",
                "tracks": [
                    {"path": str(FIXTURES / "clicks.wav"), "genre": "trap", "mood": "energetic"},
                    {"path": str(FIXTURES / "clicks.wav"), "genre": "drill", "mood": "calm"},
                ],
            }
        ),
        encoding="utf-8",
    )
    output = tmp_path / "out" / "e2.json"

    code = harness.main(
        [
            "--dataset",
            str(dataset),
            "--classifier",
            "heuristic",
            "--workspace",
            str(tmp_path / "ws"),
            "--output",
            str(output),
        ]
    )

    assert code == 0
    captured = capsys.readouterr()
    assert "Evaluated 2 track(s)" in captured.out
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["dataset"]["tracks_total"] == 2
    assert report["metrics"]["genre"]["count"] == 2
    # Same audio twice: one label correct, one wrong -> 0.5 top-1.
    assert report["metrics"]["genre"]["top1_accuracy"] == 0.5
    assert report["metrics"]["mood"]["top1_accuracy"] == 0.5
    assert set(report["metrics"]["genre"]["per_label"]) >= {"trap", "drill"}

    # --max-tracks/--classifier clap failure without optional deps exits with code 2.
    capped = harness.main(
        ["--dataset", str(dataset), "--max-tracks", "1", "--workspace", str(tmp_path / "ws")]
    )
    assert capped == 0
    assert json.loads(capsys.readouterr().out)["dataset"]["tracks_evaluated"] == 1

    trial = harness.evaluate_dataset(
        dataset, classifier_name="heuristic", settings=Settings(workspace_root=tmp_path / "ws", env="test"), max_tracks=1
    )
    assert trial["dataset"]["tracks_evaluated"] == 1


def test_dataset_manifest_errors(tmp_path: Path) -> None:
    harness: Any = _load_harness()

    with pytest.raises(FileNotFoundError):
        harness.load_dataset(tmp_path / "missing.json")

    empty = tmp_path / "empty.json"
    empty.write_text(json.dumps({"tracks": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="tracks"):
        harness.load_dataset(empty)

    bad_entry = tmp_path / "bad.json"
    bad_entry.write_text(
        json.dumps({"tracks": [{"path": "x.wav", "genre": "trap"}]}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="path, genre and mood"):
        harness.load_dataset(bad_entry)

    missing_audio = tmp_path / "missing_audio.json"
    missing_audio.write_text(
        json.dumps({"tracks": [{"path": "nope.wav", "genre": "trap", "mood": "dark"}]}),
        encoding="utf-8",
    )
    with pytest.raises(FileNotFoundError, match="audio not found"):
        harness.load_dataset(missing_audio)

    code = harness.main(["--dataset", str(tmp_path / "missing.json")])
    assert code == 2


def test_dataset_manifest_normalizes_and_validates_taxonomy(tmp_path: Path) -> None:
    harness: Any = _load_harness()
    manifest = tmp_path / "aliases.json"
    manifest.write_text(
        json.dumps(
            {
                "tracks": [
                    {
                        "path": str(FIXTURES / "clicks.wav"),
                        "genre": "necro",
                        "mood": "melancholic",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    dataset = harness.load_dataset(manifest)
    track = dataset["tracks"][0]
    assert track["genre"] == "trap"
    assert track["mood"] == "sad"
    assert track["raw_genre"] == "necro"
    assert track["raw_mood"] == "melancholic"

    unknown_mood = tmp_path / "unknown_mood.json"
    unknown_mood.write_text(
        json.dumps({"tracks": [{"path": str(FIXTURES / "clicks.wav"), "genre": "trap", "mood": "confused"}]}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="unknown mood"):
        harness.load_dataset(unknown_mood)

    unknown_genre = tmp_path / "unknown_genre.json"
    unknown_genre.write_text(
        json.dumps({"tracks": [{"path": str(FIXTURES / "clicks.wav"), "genre": "polka", "mood": "dark"}]}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="unknown genre"):
        harness.load_dataset(unknown_genre)


def test_metric_helpers() -> None:
    harness: Any = _load_harness()

    assert harness.expected_calibration_error([], []) == 0.0
    # All predictions confidently right: ECE = 0.
    assert harness.expected_calibration_error([1.0, 1.0], [True, True]) == 0.0
    # Confidently wrong with p=0.8 and 0.6 -> mean gap 0.7.
    assert harness.expected_calibration_error([0.8, 0.6], [False, False]) == pytest.approx(0.7)
    assert harness._percentile([10.0], 0.9) == 10.0
    assert harness._percentile([], 0.5) == 0.0
    assert harness._percentile([1.0, 2.0, 3.0], 0.5) == pytest.approx(2.0)

    metrics = harness.compute_classification_metrics(
        truths=["trap", "rock", "rock"],
        predictions=["trap", "pop", "rock"],
        top3=[["trap", "drill"], ["pop", "rock"], ["rock", "pop"]],
        confidences=[0.9, 0.4, 0.8],
    )
    assert metrics["top1_accuracy"] == pytest.approx(2 / 3, abs=1e-3)
    assert metrics["top3_accuracy"] == 1.0
    assert metrics["per_label"]["rock"]["support"] == 2
    assert metrics["per_label"]["rock"]["recall"] == pytest.approx(0.5)
    empty = harness.compute_classification_metrics(
        truths=[], predictions=[], top3=[], confidences=[]
    )
    assert empty["count"] == 0
