"""E2 evaluation harness: genre/mood classification on a labeled local dataset.

The harness is deterministic and offline. It runs the full analysis pipeline for each
track with a selectable classifier (`heuristic` by default, or `clap` when the optional
`laion-clap` + `torch` dependencies and model weights are installed) and reports top-1 /
top-3 accuracy, macro-F1, mood precision/recall, ECE and latency.

Dataset manifest format (JSON, paths are relative to the manifest file):

```json
{
  "schema_version": 1,
  "name": "internal-e2",
  "tracks": [
    {"path": "audio/track_001.wav", "genre": "trap", "mood": "dark"}
  ]
}
```

Usage:
    python scripts/evaluate_genre_mood.py --dataset path/to/dataset.json \
        --classifier heuristic --output results/e2_heuristic.json
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.analysis.analyzer import TrackAnalyzer  # noqa: E402
from app.analysis.classify import (  # noqa: E402
    get_classifier,
    normalize_genre,
    normalize_mood,
)
from app.config import Settings  # noqa: E402

EVAL_VERSION = 1
ECE_BINS = 10


def _percentile(values: Sequence[float], quantile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * quantile
    lower = int(rank)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = rank - lower
    return ordered[lower] * (1.0 - fraction) + ordered[upper] * fraction


def expected_calibration_error(
    confidences: Sequence[float], correct: Sequence[bool], bins: int = ECE_BINS
) -> float:
    total = len(confidences)
    if total == 0:
        return 0.0
    bucket_count = [0] * bins
    bucket_conf = [0.0] * bins
    bucket_correct = [0] * bins
    for confidence, is_correct in zip(confidences, correct, strict=True):
        clamped = min(1.0, max(0.0, float(confidence)))
        index = min(bins - 1, int(clamped * bins))
        bucket_count[index] += 1
        bucket_conf[index] += clamped
        bucket_correct[index] += 1 if is_correct else 0
    error = 0.0
    for count, conf_sum, correct_sum in zip(
        bucket_count, bucket_conf, bucket_correct, strict=True
    ):
        if count == 0:
            continue
        accuracy = correct_sum / count
        average_confidence = conf_sum / count
        error += (count / total) * abs(accuracy - average_confidence)
    return round(error, 6)


def per_label_scores(
    truths: Sequence[str], predictions: Sequence[str]
) -> dict[str, dict[str, float | int]]:
    labels = sorted(set(truths) | set(predictions))
    scores: dict[str, dict[str, float | int]] = {}
    for label in labels:
        true_positive = sum(
            1 for truth, pred in zip(truths, predictions, strict=True) if truth == label and pred == label
        )
        predicted = sum(1 for pred in predictions if pred == label)
        actual = sum(1 for truth in truths if truth == label)
        precision = true_positive / predicted if predicted else 0.0
        recall = true_positive / actual if actual else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        scores[label] = {
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
            "support": actual,
        }
    return scores


def _macro_average(per_label: dict[str, dict[str, float | int]], key: str) -> float:
    if not per_label:
        return 0.0
    return round(sum(float(scores[key]) for scores in per_label.values()) / len(per_label), 4)


def compute_classification_metrics(
    *,
    truths: Sequence[str],
    predictions: Sequence[str],
    top3: Sequence[Sequence[str]],
    confidences: Sequence[float],
) -> dict[str, Any]:
    total = len(truths)
    if total == 0:
        return {
            "count": 0,
            "top1_accuracy": 0.0,
            "top3_accuracy": 0.0,
            "macro_f1": 0.0,
            "macro_precision": 0.0,
            "macro_recall": 0.0,
            "ece": 0.0,
            "per_label": {},
        }
    top1_correct = [
        truth == pred for truth, pred in zip(truths, predictions, strict=True)
    ]
    top3_correct = [
        truth in candidates for truth, candidates in zip(truths, top3, strict=True)
    ]
    per_label = per_label_scores(truths, predictions)
    return {
        "count": total,
        "top1_accuracy": round(sum(top1_correct) / total, 4),
        "top3_accuracy": round(sum(top3_correct) / total, 4),
        "macro_f1": _macro_average(per_label, "f1"),
        "macro_precision": _macro_average(per_label, "precision"),
        "macro_recall": _macro_average(per_label, "recall"),
        "ece": expected_calibration_error(confidences, top1_correct),
        "per_label": per_label,
    }


def _resolve_track_path(manifest_path: Path, raw_path: str) -> Path:
    path = Path(raw_path)
    return path if path.is_absolute() else (manifest_path.parent / path)


def load_dataset(manifest_path: Path) -> dict[str, Any]:
    if not manifest_path.is_file():
        raise FileNotFoundError(f"dataset manifest not found: {manifest_path}")
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("dataset manifest must be a JSON object")
    tracks = payload.get("tracks")
    if not isinstance(tracks, list) or not tracks:
        raise ValueError("dataset manifest must contain a non-empty 'tracks' list")
    parsed: list[dict[str, Any]] = []
    for index, entry in enumerate(tracks):
        if not isinstance(entry, dict):
            raise ValueError(f"tracks[{index}] must be an object")
        raw_path = entry.get("path")
        raw_genre = str(entry.get("genre") or "").strip()
        raw_mood = str(entry.get("mood") or "").strip()
        if not raw_path or not raw_genre or not raw_mood:
            raise ValueError(f"tracks[{index}] requires path, genre and mood")
        try:
            genre = normalize_genre(raw_genre)
        except ValueError as exc:
            raise ValueError(f"tracks[{index}] {exc}") from exc
        try:
            mood = normalize_mood(raw_mood)
        except ValueError as exc:
            raise ValueError(f"tracks[{index}] {exc}") from exc
        path = _resolve_track_path(manifest_path, str(raw_path))
        if not path.is_file():
            raise FileNotFoundError(f"tracks[{index}] audio not found: {path}")
        parsed.append(
            {
                "path": path,
                "display_path": str(raw_path),
                "genre": genre,
                "mood": mood,
                "raw_genre": raw_genre if raw_genre != genre else None,
                "raw_mood": raw_mood if raw_mood != mood else None,
                "id": str(entry.get("id") or f"track-{index + 1}"),
            }
        )
    return {
        "schema_version": payload.get("schema_version", 1),
        "name": str(payload.get("name") or manifest_path.stem),
        "description": payload.get("description"),
        "tracks": parsed,
    }


def evaluate_dataset(
    dataset_path: Path,
    *,
    classifier_name: str = "heuristic",
    settings: Settings | None = None,
    max_tracks: int | None = None,
) -> dict[str, Any]:
    dataset = load_dataset(dataset_path)
    classifier = get_classifier(classifier_name)
    analyzer = TrackAnalyzer(classifier=classifier)
    resolved_settings = settings or Settings(env="test")

    tracks = dataset["tracks"]
    if max_tracks is not None:
        tracks = tracks[: max(0, max_tracks)]

    genre_truth: list[str] = []
    genre_pred: list[str] = []
    genre_top3: list[list[str]] = []
    genre_conf: list[float] = []
    mood_truth: list[str] = []
    mood_pred: list[str] = []
    mood_conf: list[float] = []
    latencies: list[float] = []
    predictions: list[dict[str, Any]] = []

    for entry in tracks:
        started = time.perf_counter()
        analysis = analyzer.analyze(
            entry["path"],
            track_id=entry["id"],
            settings=resolved_settings,
        )
        latency_ms = (time.perf_counter() - started) * 1000.0
        latencies.append(latency_ms)
        genre_info = analysis.genre
        mood_info = analysis.mood
        predicted_genre = genre_info.label if genre_info else ""
        predicted_mood = mood_info.label if mood_info else ""
        top3 = (
            [predicted_genre] + [name for name, _ in genre_info.alternatives[:2]]
            if genre_info
            else [""]
        )

        genre_truth.append(entry["genre"])
        genre_pred.append(predicted_genre)
        genre_top3.append(top3)
        genre_conf.append(genre_info.confidence if genre_info else 0.0)
        mood_truth.append(entry["mood"])
        mood_pred.append(predicted_mood)
        mood_conf.append(mood_info.confidence if mood_info else 0.0)

        truth_payload: dict[str, Any] = {"genre": entry["genre"], "mood": entry["mood"]}
        if entry["raw_genre"] or entry["raw_mood"]:
            truth_payload["raw"] = {
                "genre": entry["raw_genre"] or entry["genre"],
                "mood": entry["raw_mood"] or entry["mood"],
            }
        predictions.append(
            {
                "id": entry["id"],
                "path": entry["display_path"],
                "truth": truth_payload,
                "prediction": {
                    "genre": predicted_genre,
                    "genre_confidence": genre_info.confidence if genre_info else 0.0,
                    "genre_top3": top3,
                    "mood": predicted_mood,
                    "mood_confidence": mood_info.confidence if mood_info else 0.0,
                },
                "correct_top1_genre": predicted_genre == entry["genre"],
                "correct_top3_genre": entry["genre"] in top3,
                "correct_mood": predicted_mood == entry["mood"],
                "latency_ms": round(latency_ms, 2),
                "models": analysis.models.model_dump(mode="json"),
            }
        )

    genre_metrics = compute_classification_metrics(
        truths=genre_truth,
        predictions=genre_pred,
        top3=genre_top3,
        confidences=genre_conf,
    )
    mood_metrics = compute_classification_metrics(
        truths=mood_truth,
        predictions=mood_pred,
        top3=[[pred] for pred in mood_pred],
        confidences=mood_conf,
    )
    return {
        "schema_version": EVAL_VERSION,
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dataset": {
            "name": dataset["name"],
            "description": dataset["description"],
            "tracks_total": len(dataset["tracks"]),
            "tracks_evaluated": len(tracks),
        },
        "classifier": {
            "requested": classifier_name,
            "genre_model": predictions[0]["models"].get("genre") if predictions else None,
            "mood_model": predictions[0]["models"].get("mood") if predictions else None,
        },
        "metrics": {
            "genre": genre_metrics,
            "mood": mood_metrics,
            "latency_ms": {
                "mean": round(sum(latencies) / len(latencies), 2) if latencies else 0.0,
                "p50": round(_percentile(latencies, 0.5), 2),
                "p90": round(_percentile(latencies, 0.9), 2),
            },
        },
        "predictions": predictions,
    }


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Evaluate genre/mood classification (E2) on a labeled local dataset."
    )
    parser.add_argument("--dataset", required=True, type=Path, help="Path to dataset manifest JSON.")
    parser.add_argument(
        "--classifier",
        default="heuristic",
        help="Classifier name from app.analysis.classify.get_classifier (heuristic, clap).",
    )
    parser.add_argument("--output", type=Path, default=None, help="Optional JSON results path.")
    parser.add_argument(
        "--max-tracks", type=int, default=None, help="Evaluate only the first N tracks."
    )
    parser.add_argument(
        "--workspace",
        type=Path,
        default=None,
        help="Workspace root passed to Settings (only needed for non-WAV decoding).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings(env="test", **({"workspace_root": args.workspace} if args.workspace else {}))
    try:
        report = evaluate_dataset(
            args.dataset,
            classifier_name=args.classifier,
            settings=settings,
            max_tracks=args.max_tracks,
        )
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.output is not None:
        _write_json(args.output, report)
        metrics = report["metrics"]
        print(
            f"Evaluated {report['dataset']['tracks_evaluated']} track(s) -> {args.output} "
            f"(genre top-1 {metrics['genre']['top1_accuracy']}, "
            f"top-3 {metrics['genre']['top3_accuracy']}, "
            f"macro-F1 {metrics['genre']['macro_f1']})"
        )
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
