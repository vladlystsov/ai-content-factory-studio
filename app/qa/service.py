from __future__ import annotations

import subprocess
from pathlib import Path

from app.config import Settings
from app.contracts import EditDecisionList, QaCheck, QaReport, QaStatus, RenderManifest
from app.media.probe import MediaProbe


def _status_for(ok: bool, *, warn: bool = False) -> QaStatus:
    if ok:
        return QaStatus.WARN if warn else QaStatus.PASS
    return QaStatus.FAIL


def _overall(checks: list[QaCheck]) -> tuple[QaStatus, float]:
    if not checks:
        return QaStatus.PASS, 1.0
    statuses = [check.status for check in checks]
    if any(status == QaStatus.FAIL for status in statuses):
        overall = QaStatus.FAIL
    elif any(status == QaStatus.WARN for status in statuses):
        overall = QaStatus.WARN
    else:
        overall = QaStatus.PASS
    score = sum(1.0 if s == QaStatus.PASS else 0.5 if s == QaStatus.WARN else 0.0 for s in statuses) / len(statuses)
    return overall, round(score, 4)


def _run_ffmpeg_text(cmd: list[str], *, timeout_sec: int = 120) -> str:
    completed = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout_sec,
        check=False,
    )
    # ffmpeg often prints filters to stderr
    return (completed.stderr or "") + "\n" + (completed.stdout or "")


def _parse_loudness(output: str) -> float | None:
    # volumedetect prints: mean_volume: -16.2 dB / max_volume: -0.2 dB
    for line in output.splitlines():
        line = line.strip()
        if "mean_volume:" in line and "dB" in line:
            try:
                part = line.split("mean_volume:", 1)[1].strip().split(" dB", 1)[0]
                return float(part)
            except ValueError:
                return None
    return None


def _parse_black_duration(output: str) -> float:
    # blackdetect lines include black_duration:0.52
    total = 0.0
    for line in output.splitlines():
        if "black_duration:" in line:
            try:
                chunk = line.split("black_duration:", 1)[1]
                value = chunk.split()[0].split(",")[0]
                total += float(value)
            except ValueError:
                continue
    return round(total, 3)


def _parse_freeze_duration(output: str) -> float:
    total = 0.0
    for line in output.splitlines():
        if "freeze_duration:" in line:
            try:
                chunk = line.split("freeze_duration:", 1)[1]
                value = chunk.split()[0].split(",")[0]
                total += float(value)
            except ValueError:
                continue
    return round(total, 3)


def _parse_scene_times(output: str) -> list[float]:
    times: list[float] = []
    for line in output.splitlines():
        if "pts_time:" not in line:
            continue
        try:
            chunk = line.split("pts_time:", 1)[1]
            value = chunk.split()[0].strip()
            times.append(float(value))
        except ValueError:
            continue
    # unique-ish sorted
    out: list[float] = []
    for t in sorted(times):
        if not out or abs(t - out[-1]) > 0.02:
            out.append(round(t, 6))
    return out


def _scene_cut_check(expected_cuts_sec: list[float], scene_times: list[float]) -> QaCheck:
    # Compare only interior cuts (exclude 0 and final frame).
    interior = [c for c in expected_cuts_sec if 0.01 < c < (expected_cuts_sec[-1] - 0.01)] if expected_cuts_sec else []
    if not interior:
        return QaCheck(
            id="sync.scene_cut",
            status=QaStatus.PASS,
            metric={"matched": 0, "expected": 0, "max_error_ms": 0.0, "mean_error_ms": 0.0},
            threshold={"max_error_ms": 100, "mean_error_ms": 50},
            message="No interior cuts to compare",
        )
    if not scene_times:
        return QaCheck(
            id="sync.scene_cut",
            status=QaStatus.WARN,
            metric={"matched": 0, "expected": len(interior), "scene_count": 0},
            threshold={"max_error_ms": 100, "mean_error_ms": 50},
            message="Scene detection returned no cut candidates",
        )
    errors_ms: list[float] = []
    for cut in interior:
        nearest = min(scene_times, key=lambda t: abs(t - cut))
        errors_ms.append(abs(nearest - cut) * 1000.0)
    max_err = max(errors_ms) if errors_ms else 0.0
    mean_err = sum(errors_ms) / len(errors_ms) if errors_ms else 0.0
    ok = max_err <= 100.0 and mean_err <= 50.0
    return QaCheck(
        id="sync.scene_cut",
        status=QaStatus.PASS if ok else QaStatus.WARN,
        metric={
            "matched": len(errors_ms),
            "expected": len(interior),
            "max_error_ms": round(max_err, 2),
            "mean_error_ms": round(mean_err, 2),
            "scene_count": len(scene_times),
        },
        threshold={"max_error_ms": 100, "mean_error_ms": 50},
        message=None if ok else "Scene cuts drift from EDL cuts",
    )


def _subtitle_checks(edl: EditDecisionList) -> list[QaCheck]:
    checks: list[QaCheck] = []
    events = list(edl.subtitles.events)
    if edl.subtitles.hook is not None:
        events = [edl.subtitles.hook] + events  # type: ignore[list-item]
    # Reading speed / empty
    too_fast = []
    empty = []
    overlaps = []
    prev_end = None
    for idx, event in enumerate(edl.subtitles.events):
        text = event.text.strip()
        duration = max(0.001, event.end - event.start)
        cps = len(text.replace(" ", "")) / duration
        if not text:
            empty.append(idx)
        if cps > 20.0:
            too_fast.append({"index": idx, "cps": round(cps, 2), "text": text[:60]})
        if prev_end is not None and event.start < prev_end - 0.05:
            overlaps.append({"index": idx, "start": event.start, "prev_end": prev_end})
        prev_end = event.end

    checks.append(
        QaCheck(
            id="subs.empty",
            status=QaStatus.PASS if not empty else QaStatus.FAIL,
            metric={"empty_events": empty},
            expected="no empty subtitle events",
        )
    )
    checks.append(
        QaCheck(
            id="subs.overlap",
            status=QaStatus.PASS if not overlaps else QaStatus.FAIL,
            metric={"overlaps": overlaps[:10], "count": len(overlaps)},
            threshold={"max_overlap_sec": 0.05},
        )
    )
    checks.append(
        QaCheck(
            id="subs.reading_speed",
            status=QaStatus.PASS if not too_fast else QaStatus.WARN,
            metric={"too_fast": too_fast[:10], "count": len(too_fast)},
            threshold={"max_cps": 20.0},
            message=None if not too_fast else "Есть строки с высокой скоростью чтения",
        )
    )
    return checks


def evaluate_render(
    *,
    edl: EditDecisionList,
    manifest: RenderManifest,
    probe: MediaProbe,
    ffmpeg: Path | None,
    video_path: Path,
    settings: Settings,
) -> QaReport:
    checks: list[QaCheck] = []

    # Media checks
    expected_res = [edl.resolution[0], edl.resolution[1]]
    actual_res = [probe.width, probe.height]
    checks.append(
        QaCheck(
            id="media.resolution",
            status=_status_for(actual_res == expected_res),
            metric=actual_res,
            expected=expected_res,
        )
    )

    expected_duration = manifest.duration_sec
    actual_duration = probe.duration_sec
    duration_tol = max(1.0 / max(1, edl.fps), 0.05)
    duration_ok = actual_duration is not None and abs(actual_duration - expected_duration) <= duration_tol
    checks.append(
        QaCheck(
            id="media.duration",
            status=_status_for(duration_ok),
            metric={"actual_sec": actual_duration, "expected_sec": expected_duration},
            threshold={"tolerance_sec": round(duration_tol, 3)},
        )
    )

    fps_ok = probe.fps is not None and abs(probe.fps - edl.fps) <= 0.5
    checks.append(
        QaCheck(
            id="media.fps",
            status=_status_for(fps_ok, warn=probe.fps is None),
            metric={"actual": probe.fps, "expected": edl.fps},
        )
    )

    checks.append(
        QaCheck(
            id="media.streams",
            status=_status_for(bool(probe.has_video and probe.has_audio)),
            metric={"has_video": probe.has_video, "has_audio": probe.has_audio},
            expected={"has_video": True, "has_audio": True},
        )
    )

    # Cuts/frame consistency (deterministic)
    checks.append(
        QaCheck(
            id="sync.cuts",
            status=_status_for(manifest.cuts_frames[0] == 0 and manifest.cuts_frames[-1] == manifest.duration_frames),
            metric={
                "cuts_count": len(manifest.cuts_frames),
                "first": manifest.cuts_frames[0],
                "last": manifest.cuts_frames[-1],
                "duration_frames": manifest.duration_frames,
            },
            expected="cuts start at 0 and end at duration_frames",
        )
    )

    checks.extend(_subtitle_checks(edl))

    # FFmpeg-based checks (best effort)
    if ffmpeg is not None and video_path.is_file():
        # Scene-vs-cut detection
        try:
            out = _run_ffmpeg_text(
                [
                    str(ffmpeg),
                    "-hide_banner",
                    "-i",
                    str(video_path),
                    "-vf",
                    "select='gt(scene,0.20)',showinfo",
                    "-an",
                    "-f",
                    "null",
                    "-",
                ],
                timeout_sec=180,
            )
            checks.append(_scene_cut_check(manifest.cuts_sec, _parse_scene_times(out)))
        except Exception as exc:  # noqa: BLE001
            checks.append(
                QaCheck(
                    id="sync.scene_cut",
                    status=QaStatus.WARN,
                    metric={"error": str(exc)[:200]},
                    threshold={"max_error_ms": 100, "mean_error_ms": 50},
                    message="Scene detection failed",
                )
            )
        # Loudness/volume
        try:
            out = _run_ffmpeg_text(
                [str(ffmpeg), "-hide_banner", "-i", str(video_path), "-af", "volumedetect", "-f", "null", "-"],
                timeout_sec=120,
            )
            mean_volume = _parse_loudness(out)
            if mean_volume is None:
                checks.append(
                    QaCheck(
                        id="audio.loudness",
                        status=QaStatus.WARN,
                        metric={"mean_volume_db": None},
                        message="Не удалось измерить громкость",
                    )
                )
            else:
                # Very rough sanity check: not silent, not absurdly hot.
                ok = -45.0 <= mean_volume <= -5.0
                checks.append(
                    QaCheck(
                        id="audio.loudness",
                        status=_status_for(ok, warn=not ok and mean_volume > -60.0),
                        metric={"mean_volume_db": mean_volume},
                        threshold={"min_db": -45.0, "max_db": -5.0},
                    )
                )
        except Exception as exc:  # noqa: BLE001
            checks.append(QaCheck(id="audio.loudness", status=QaStatus.WARN, metric={"error": str(exc)[:200]}))

        # Black/freeze detection
        try:
            out = _run_ffmpeg_text(
                [
                    str(ffmpeg),
                    "-hide_banner",
                    "-i",
                    str(video_path),
                    "-vf",
                    "blackdetect=d=0.5:pix_th=0.10,freezedetect=n=-50dB:d=1.0",
                    "-an",
                    "-f",
                    "null",
                    "-",
                ],
                timeout_sec=180,
            )
            black_sec = _parse_black_duration(out)
            freeze_sec = _parse_freeze_duration(out)
            checks.append(
                QaCheck(
                    id="visual.black_frames",
                    status=QaStatus.PASS if black_sec <= 0.5 else QaStatus.WARN,
                    metric={"black_duration_sec": black_sec},
                    threshold={"max_black_duration_sec": 0.5},
                )
            )
            checks.append(
                QaCheck(
                    id="visual.freeze",
                    status=QaStatus.PASS if freeze_sec <= 1.0 else QaStatus.WARN,
                    metric={"freeze_duration_sec": freeze_sec},
                    threshold={"max_freeze_duration_sec": 1.0},
                )
            )
        except Exception as exc:  # noqa: BLE001
            checks.append(QaCheck(id="visual.black_frames", status=QaStatus.WARN, metric={"error": str(exc)[:200]}))
            checks.append(QaCheck(id="visual.freeze", status=QaStatus.WARN, metric={"error": str(exc)[:200]}))

    overall, score = _overall(checks)
    return QaReport(
        job_id=manifest.job_id,
        variant=manifest.variant,
        status=overall,
        score=score,
        checks=checks,
        llm_review=None,
        artifacts={},
    )
