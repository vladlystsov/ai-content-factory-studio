"""Ad-hoc E2 report analysis: raw vs in-taxonomy subsets and confidence buckets."""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPORT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "docs" / "evaluations" / "e2" / "e2_heuristic_full.json"
DATASET_JSON = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(r"G:\Games\generic\data\dataset_ready\dataset.json")

MODEL_GENRES = ["trap", "hip-hop", "drill", "r&b", "pop", "rock", "electronic", "lo-fi"]
MODEL_MOODS = ["dark", "energetic", "calm", "happy", "sad", "aggressive", "neutral"]

# Hypothetical semantic mapping for labels outside the model taxonomy (sensitivity check only).
GENRE_SEMANTIC = {"necro": "trap", "witch house": "electronic"}
MOOD_SEMANTIC = {
    "melancholic": "sad",
    "dreamy": "calm",
    "atmospheric": "calm",
    "chill": "calm",
    "melodic": "calm",
    "romantic": "calm",
    "epic": "energetic",
    "hard": "aggressive",
    "uplifting": "happy",
}


def per_label(truths, preds):
    labels = sorted(set(truths) | set(preds))
    out = {}
    for label in labels:
        tp = sum(1 for t, p in zip(truths, preds, strict=False) if t == label and p == label)
        pred_n = sum(1 for p in preds if p == label)
        actual = sum(1 for t in truths if t == label)
        precision = tp / pred_n if pred_n else 0.0
        recall = tp / actual if actual else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        out[label] = {"precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4), "support": actual, "predicted": pred_n}
    return out


def macro(per, key):
    return round(sum(v[key] for v in per.values()) / len(per), 4) if per else 0.0


def ece(conf, correct, bins=10):
    total = len(conf)
    if total == 0:
        return 0.0
    counts = [0] * bins
    conf_sums = [0.0] * bins
    corr_sums = [0] * bins
    for c, ok in zip(conf, correct, strict=False):
        c = min(1.0, max(0.0, float(c)))
        idx = min(bins - 1, int(c * bins))
        counts[idx] += 1
        conf_sums[idx] += c
        corr_sums[idx] += 1 if ok else 0
    err = 0.0
    for n, cs, oks in zip(counts, conf_sums, corr_sums, strict=False):
        if n:
            err += (n / total) * abs(oks / n - cs / n)
    return round(err, 4)


def metrics(truths, preds, top3, confs):
    n = len(truths)
    if not n:
        return {"count": 0}
    per = per_label(truths, preds)
    correct = [t == p for t, p in zip(truths, preds, strict=False)]
    return {
        "count": n,
        "top1": round(sum(correct) / n, 4),
        "top3": round(sum(t in c for t, c in zip(truths, top3, strict=False)) / n, 4) if top3 else None,
        "macro_f1": macro(per, "f1"),
        "macro_precision": macro(per, "precision"),
        "macro_recall": macro(per, "recall"),
        "ece": ece(confs, correct),
        "per_label": per,
    }


def strip_per(d):
    return {k: v for k, v in d.items() if k != "per_label"}


def main():
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    ds = json.loads(DATASET_JSON.read_text(encoding="utf-8"))
    by_id = {t["id"]: t for t in ds["tracks"]}
    preds = report["predictions"]
    print("report:", REPORT.name, "| classifier:", report["classifier"], "| n:", len(preds))
    print("overall harness:", {k: {kk: vv for kk, vv in v.items() if kk != "per_label"} for k, v in report["metrics"].items()})

    for task, tax in (("genre", MODEL_GENRES), ("mood", MODEL_MOODS)):
        rows = []
        for p in preds:
            t = by_id[p["id"]]
            if task == "genre":
                rows.append((t["genre"], p["prediction"]["genre"], p["prediction"]["genre_top3"], p["prediction"]["genre_confidence"], t))
            else:
                rows.append((t["mood"], p["prediction"]["mood"], [p["prediction"]["mood"]], p["prediction"]["mood_confidence"], t))
        truths = [r[0] for r in rows]
        preds_ = [r[1] for r in rows]
        top3 = [r[2] for r in rows]
        confs = [r[3] for r in rows]
        subset_idx = [i for i, r in enumerate(rows) if r[0] in tax]
        m_all = metrics(truths, preds_, top3, confs)
        m_sub = metrics([truths[i] for i in subset_idx], [preds_[i] for i in subset_idx], [top3[i] for i in subset_idx], [confs[i] for i in subset_idx])
        print(f"\n== {task} ==")
        print("all:", strip_per(m_all))
        print("in-taxonomy:", strip_per(m_sub))
        print("truth dist (all):", dict(Counter(truths)))
        print("pred dist (all):", dict(Counter(preds_)))
        # confusion top errors
        errors = Counter((t, p) for t, p in zip(truths, preds_, strict=False) if t != p)
        print("top errors:", errors.most_common(8))
        # confidence buckets
        for lo, hi in ((0.0, 0.5), (0.5, 1.01)):
            idx = [i for i, c in enumerate(confs) if lo <= c < hi]
            if idx:
                acc = sum(truths[i] == preds_[i] for i in idx) / len(idx)
                print(f"conf [{lo:.1f},{hi:.1f}): n={len(idx)} acc={acc:.4f} mean_conf={sum(confs[i] for i in idx)/len(idx):.4f}")
        # sensitivity: semantic mapping of non-taxonomy truth labels
        smap = GENRE_SEMANTIC if task == "genre" else MOOD_SEMANTIC
        mapped_truths = [smap.get(t, t) for t in truths]
        m_mapped = metrics(mapped_truths, preds_, top3, confs)
        print("semantic-mapped all:", strip_per(m_mapped))
        # first-canonical-tag mapping for mood
        if task == "mood":
            fc_truths = []
            for i, t in enumerate(truths):
                if t in MODEL_MOODS:
                    fc_truths.append(t)
                else:
                    tags = by_id[[r[4]["id"] for r in rows][i]]["moods"]
                    fc = next((m for m in tags if m in MODEL_MOODS), smap.get(t, t))
                    fc_truths.append(fc)
            m_fc = metrics(fc_truths, preds_, top3, confs)
            print("first-canonical-tag all:", strip_per(m_fc))
        if task == "genre":
            print("per-genre all:", json.dumps(m_all["per_label"], ensure_ascii=False))
            print("per-genre in-tax:", json.dumps(m_sub["per_label"], ensure_ascii=False))
            print("per-genre mapped:", json.dumps(m_mapped["per_label"], ensure_ascii=False))
        else:
            print("per-mood all:", json.dumps(m_all["per_label"], ensure_ascii=False))
            print("per-mood in-tax:", json.dumps(m_sub["per_label"], ensure_ascii=False))


if __name__ == "__main__":
    main()
