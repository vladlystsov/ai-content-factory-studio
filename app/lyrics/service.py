from __future__ import annotations

import os
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.config import Settings
from app.contracts import EditDecisionList, LyricsDocument, LyricsFlags, ProjectManifest
from app.contracts.lyrics import LyricsLine, LyricsWord
from app.contracts.project import EdlRef, LyricsRef
from app.db.models import Project, Track, User, Workspace
from app.footage.planner import lyrics_subtitle_events
from app.lyrics.errors import LyricsNotFound, LyricsValidationError
from app.lyrics.formats import (
    format_ass,
    format_srt,
    issues_from_flags,
    normalize_document,
    parse_import,
    to_lrc_document,
)
from app.lyrics.lrc import format_lrc
from app.projects.service import ProjectService, SyncOutcome, read_manifest
from app.tracks.service import TrackService

MAX_LYRICS_IMPORT_BYTES = 2 * 1024 * 1024


def lyrics_json_rel_path(track_id: str) -> str:
    return f"lyrics/{track_id}/lyrics.json"


def lyrics_lrc_rel_path(track_id: str) -> str:
    return f"lyrics/{track_id}/lyrics.lrc"


def edl_rel_path(track_id: str) -> str:
    return f"tracks/{track_id}/edl.json"


@dataclass
class LyricsBundle:
    document: LyricsDocument
    lrc: str
    path: str
    manifest: ProjectManifest
    sync: SyncOutcome | None = None


class LyricsService:
    """File-backed lyrics storage with a pointer in project.json.

    `lyrics/<track_id>/lyrics.json` is the portable source of truth for a track,
    `lyrics.lrc` is the derived interchange copy, and `project.json` stores the
    active track's `LyricsRef`.
    """

    def __init__(
        self,
        *,
        settings: Settings,
        projects: ProjectService,
        tracks: TrackService,
    ) -> None:
        self.settings = settings
        self.projects = projects
        self.tracks = tracks

    # ------------------------------------------------------------------ paths
    def _project_dir(self, user: User, project: Project) -> Path:
        return self.projects.project_dir(user.id, project.id)

    def _json_path(self, project_dir: Path, track_id: str) -> Path:
        return project_dir / lyrics_json_rel_path(track_id)

    def _lrc_path(self, project_dir: Path, track_id: str) -> Path:
        return project_dir / lyrics_lrc_rel_path(track_id)

    # ------------------------------------------------------------------ io
    def _read_document(self, project_dir: Path, track_id: str) -> LyricsDocument | None:
        path = self._json_path(project_dir, track_id)
        if not path.is_file():
            return None
        try:
            document = LyricsDocument.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValidationError) as exc:
            raise LyricsValidationError(f"Файл lyrics.json повреждён: {exc}") from exc
        if document.track_id != track_id:
            raise LyricsValidationError("lyrics.json относится к другому треку")
        return document

    @staticmethod
    def _atomic_write(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)

    def _write_document(
        self,
        project_dir: Path,
        track: Track,
        document: LyricsDocument,
        *,
        existing: LyricsDocument | None,
    ) -> str:
        json_path = self._json_path(project_dir, track.id)
        lrc_path = self._lrc_path(project_dir, track.id)
        if existing is not None and json_path.is_file():
            shutil.copy2(json_path, json_path.parent / f"lyrics.v{existing.version}.json")
        lrc_text = format_lrc(
            to_lrc_document(
                document,
                metadata={"ti": track.title, "ar": track.artist},
            )
        )
        self._atomic_write(
            json_path,
            document.model_dump_json(indent=2) + "\n",
        )
        self._atomic_write(lrc_path, lrc_text)
        return lrc_text

    def _write_lrc_only(self, project_dir: Path, track: Track, document: LyricsDocument) -> str:
        lrc_text = format_lrc(
            to_lrc_document(
                document,
                metadata={"ti": track.title, "ar": track.artist},
            )
        )
        self._atomic_write(self._lrc_path(project_dir, track.id), lrc_text)
        return lrc_text

    def _sync_edl_subtitles(
        self,
        project_dir: Path,
        track: Track,
        document: LyricsDocument,
    ) -> EdlRef | None:
        """Mirror timed lyrics into the persisted EDL subtitle events.

        Tracks without an EDL are left untouched. Existing hook text, subtitle
        style and transforms are preserved; only the timed lyric events are
        replaced so timeline previews reflect saved lyrics immediately.
        """
        edl_path = project_dir / edl_rel_path(track.id)
        if not edl_path.is_file():
            return None
        try:
            edl = EditDecisionList.model_validate_json(edl_path.read_text(encoding="utf-8"))
        except (OSError, ValidationError):
            return None
        if edl.track_id != track.id:
            return None
        events = lyrics_subtitle_events(
            document,
            duration_sec=edl.duration_sec,
            fragment_start_sec=edl.fragment.start,
        )
        if events == edl.subtitles.events:
            return None
        subtitles = edl.subtitles.model_copy(update={"events": events})
        updated = edl.model_copy(update={"subtitles": subtitles})
        # Re-validate the full EDL so duration/overlap constraints are enforced.
        updated = EditDecisionList.model_validate(updated.model_dump(by_alias=True))

        track_dir = edl_path.parent
        backups: list[int] = []
        for path in track_dir.glob("edl.v*.json"):
            suffix = path.stem.removeprefix("edl.v")
            if suffix.isdigit():
                backups.append(int(suffix))
        previous_version = (max(backups) if backups else 0) + 1
        shutil.copy2(edl_path, track_dir / f"edl.v{previous_version}.json")
        new_version = previous_version + 1
        self._atomic_write(
            edl_path,
            updated.model_dump_json(indent=2, by_alias=True) + "\n",
        )
        return EdlRef(id=updated.edl_id, path=edl_rel_path(track.id), version=new_version)

    # ------------------------------------------------------------------ query
    def get(
        self,
        *,
        user: User,
        workspace: Workspace,
        track_id: str,
    ) -> LyricsBundle:
        track, project = self.tracks.get_track(workspace, track_id)
        project_dir = self._project_dir(user, project)
        document = self._read_document(project_dir, track.id)
        if document is None:
            raise LyricsNotFound(track_id)
        lrc_path = self._lrc_path(project_dir, track.id)
        if lrc_path.is_file():
            lrc_text = lrc_path.read_text(encoding="utf-8")
        else:
            lrc_text = self._write_lrc_only(project_dir, track, document)
        manifest = self.tracks.get_manifest(user.id, project.id)
        return LyricsBundle(
            document=document,
            lrc=lrc_text,
            path=lyrics_json_rel_path(track.id),
            manifest=manifest,
        )

    # ------------------------------------------------------------------ mutate
    def save(
        self,
        *,
        user: User,
        workspace: Workspace,
        track_id: str,
        document: LyricsDocument,
        sync: bool = True,
    ) -> LyricsBundle:
        track, project = self.tracks.get_track(workspace, track_id)
        project_dir = self._project_dir(user, project)
        existing = self._read_document(project_dir, track.id)
        normalized = normalize_document(
            document,
            track_id=track.id,
            existing=existing,
            bump_version=True,
        )
        lrc_text = self._write_document(
            project_dir,
            track,
            normalized,
            existing=existing,
        )
        edl_ref = self._sync_edl_subtitles(project_dir, track, normalized)
        manifest, outcome = self._update_manifest(
            user=user,
            workspace=workspace,
            project=project,
            track=track,
            document=normalized,
            edl=edl_ref,
            sync=sync,
        )
        return LyricsBundle(
            document=normalized,
            lrc=lrc_text,
            path=lyrics_json_rel_path(track.id),
            manifest=manifest,
            sync=outcome,
        )

    def import_bytes(
        self,
        *,
        user: User,
        workspace: Workspace,
        track_id: str,
        filename: str,
        data: bytes,
        sync: bool = True,
    ) -> LyricsBundle:
        track, _project = self.tracks.get_track(workspace, track_id)
        if len(data) > MAX_LYRICS_IMPORT_BYTES:
            raise LyricsValidationError(
                f"Файл текста слишком большой (максимум {MAX_LYRICS_IMPORT_BYTES // 1024} КБ)"
            )
        document = parse_import(
            filename,
            data,
            track_id=track.id,
            duration_sec=track.duration_sec,
            language=track.language or "ru",
        )
        return self.save(
            user=user,
            workspace=workspace,
            track_id=track_id,
            document=document,
            sync=sync,
        )

    def _update_manifest(
        self,
        *,
        user: User,
        workspace: Workspace,
        project: Project,
        track: Track,
        document: LyricsDocument,
        sync: bool,
        edl: EdlRef | None = None,
    ) -> tuple[ProjectManifest, SyncOutcome | None]:
        ref = LyricsRef(
            document_id=document.document_id,
            path=lyrics_json_rel_path(track.id),
            lrc_path=lyrics_lrc_rel_path(track.id),
            version=document.version,
        )
        manifest = self.tracks.get_manifest(user.id, project.id)
        is_active = (
            manifest.track is None
            or manifest.track.asset_id == track.asset_id
            or (manifest.analysis is not None and manifest.analysis.track_id == track.id)
        )
        if not is_active:
            return manifest, None

        def _mutate(current: ProjectManifest) -> bool:
            current.lyrics = ref
            if edl is not None:
                current.edl = edl
            return True

        outcome, manifest = self.projects.mutate_manifest(
            user=user,
            workspace=workspace,
            project=project,
            mutate=_mutate,
            sync=sync,
        )
        return manifest, outcome

    def generate_draft(
        self,
        *,
        user: User,
        workspace: Workspace,
        track_id: str,
        duration_limit_sec: float | None = None,
        sync: bool = True,
    ) -> LyricsBundle:
        """Create a timed draft from analysis sections when no lyrics exist yet."""
        track, project = self.tracks.get_track(workspace, track_id)
        project_dir = self._project_dir(user, project)
        existing = self._read_document(project_dir, track.id)
        if existing is not None and existing.lines:
            return LyricsBundle(
                document=existing,
                lrc=format_lrc(
                    to_lrc_document(existing, metadata={"ti": track.title, "ar": track.artist})
                ),
                path=lyrics_json_rel_path(track.id),
                manifest=read_manifest(project_dir),
            )

        try:
            analysis, _path, _version, _warning = self.tracks.analysis_bundle(
                user=user, project=project, track=track
            )
        except Exception:
            analysis = None

        duration = float((analysis.duration_sec if analysis else None) or track.duration_sec or 30.0)
        if duration_limit_sec is not None:
            duration = min(duration, max(5.0, float(duration_limit_sec)))
        sections = list(analysis.sections) if analysis and analysis.sections else []
        if not sections:
            t = 0.0
            idx = 1
            while t < duration - 0.1:
                end = min(duration, t + 4.0)
                sections.append(type("S", (), {"label": f"part_{idx}", "start": t, "end": end})())
                t = end
                idx += 1

        labels = {
            "intro": "Интро",
            "verse": "Куплет",
            "pre_chorus": "Пред-припев",
            "pre-chorus": "Пред-припев",
            "chorus": "Припев",
            "hook": "Хук",
            "bridge": "Бридж",
            "outro": "Аутро",
            "drop": "Дроп",
            "break": "Брейк",
        }
        lines: list[LyricsLine] = []
        for _section_index, section in enumerate(sections):
            start = float(getattr(section, "start", 0.0) or 0.0)
            end = float(getattr(section, "end", start + 2.0) or (start + 2.0))
            start = max(0.0, min(start, duration))
            end = max(start + 0.5, min(end, duration))
            if start >= duration - 0.1:
                continue
            raw_label = str(getattr(section, "label", "part") or "part")
            text = labels.get(
                raw_label.lower().replace(" ", "_"), raw_label.replace("_", " ").capitalize()
            ) or "..."
            start_ms = int(round(start * 1000))
            end_ms = int(round(end * 1000))
            line_index = len(lines)
            lines.append(
                LyricsLine(
                    index=line_index,
                    start_ms=start_ms,
                    end_ms=end_ms,
                    text=text,
                    raw_text=text,
                    confidence=1.0,
                    flags=[],
                    words=[
                        LyricsWord(
                            index=0,
                            start_ms=start_ms,
                            end_ms=end_ms,
                            text=text,
                            confidence=1.0,
                        )
                    ],
                )
            )
            if len(lines) >= 48:
                break

        if not lines:
            end_ms = max(1000, min(4000, int(duration * 1000)))
            lines = [
                LyricsLine(
                    index=0,
                    start_ms=0,
                    end_ms=end_ms,
                    text="...",
                    raw_text="...",
                    confidence=1.0,
                    flags=[],
                    words=[LyricsWord(index=0, start_ms=0, end_ms=end_ms, text="...", confidence=1.0)],
                )
            ]

        raw_text = "\n".join(line.text for line in lines)
        document = LyricsDocument(
            schema_version=1,
            document_id=str(uuid.uuid4()),
            track_id=track.id,
            language="ru",
            source="imported",
            version=1,
            raw_text=raw_text,
            normalized_text=raw_text,
            lines=lines,
        )
        normalized = normalize_document(document, track_id=track.id, existing=None, bump_version=False)
        lrc_text = self._write_document(project_dir, track, normalized, existing=None)
        edl_ref = self._sync_edl_subtitles(project_dir, track, normalized)
        manifest, outcome = self._update_manifest(
            user=user,
            workspace=workspace,
            project=project,
            track=track,
            document=normalized,
            edl=edl_ref,
            sync=sync,
        )
        return LyricsBundle(
            document=normalized,
            lrc=lrc_text,
            path=lyrics_json_rel_path(track.id),
            manifest=manifest,
            sync=outcome,
        )

    # ------------------------------------------------------------------ export / validate
    def export(
        self,
        *,
        user: User,
        workspace: Workspace,
        track_id: str,
        fmt: str,
        enhanced: bool = False,
    ) -> tuple[str, str, str]:
        track, _project = self.tracks.get_track(workspace, track_id)
        bundle = self.get(user=user, workspace=workspace, track_id=track_id)
        document = bundle.document
        filename_stub = f"lyrics-{track.id[:8]}"
        if fmt == "lrc":
            lrc_document = to_lrc_document(
                document,
                metadata={"ti": track.title, "ar": track.artist},
            )
            return (
                format_lrc(lrc_document, enhanced=enhanced),
                "text/plain; charset=utf-8",
                f"{filename_stub}.lrc",
            )
        if fmt == "srt":
            return format_srt(document), "text/plain; charset=utf-8", f"{filename_stub}.srt"
        if fmt == "ass":
            return format_ass(document), "text/x-ssa; charset=utf-8", f"{filename_stub}.ass"
        raise LyricsValidationError(f"Неизвестный формат экспорта: {fmt}")

    def validate(
        self,
        *,
        user: User,
        workspace: Workspace,
        track_id: str,
        document: LyricsDocument,
    ) -> tuple[LyricsDocument, LyricsFlags, list[dict[str, Any]]]:
        track, project = self.tracks.get_track(workspace, track_id)
        project_dir = self._project_dir(user, project)
        existing = self._read_document(project_dir, track.id)
        normalized = normalize_document(
            document,
            track_id=track.id,
            existing=existing,
            bump_version=False,
        )
        return normalized, normalized.flags, issues_from_flags(normalized.flags)

    # ------------------------------------------------------------------ transcribe
    def transcribe(
        self,
        *,
        user: User,
        workspace: Workspace,
        track_id: str,
        provider: str | None = None,
        duration_limit_sec: float | None = None,
        text: str | None = None,
        sync: bool = True,
    ) -> LyricsBundle:
        from app.lyrics.transcribe import TranscribeInput, get_transcriber

        track, project = self.tracks.get_track(workspace, track_id)
        project_dir = self._project_dir(user, project)
        existing = self._read_document(project_dir, track.id)

        # resolve audio path
        from app.db.models import Asset

        asset = self.tracks.db.get(Asset, track.asset_id)  # type: ignore[attr-defined]
        if asset is None:
            raise LyricsValidationError("Аудио-ассет трека не найден")
        audio_path = (self.settings.workspace_root / str(asset.local_path)).resolve()
        if not audio_path.is_file():
            # try cache by sha256
            cached = (self.settings.workspace_root / "cache" / str(asset.sha256)).resolve()
            if cached.is_file():
                audio_path = cached
            else:
                raise LyricsValidationError("Локальный аудиофайл трека не найден")

        # gather analysis sections for draft/fallback
        sections: list[dict[str, Any]] = []
        try:
            analysis, _p, _v, _w = self.tracks.analysis_bundle(user=user, project=project, track=track)
            sections = [
                {"label": s.label, "start": float(s.start), "end": float(s.end)}
                for s in (analysis.sections or [])
            ]
        except Exception:
            sections = []

        duration = float(track.duration_sec or 30.0)
        if duration_limit_sec is not None:
            duration = min(duration, max(5.0, float(duration_limit_sec)))

        transcriber = get_transcriber(provider, self.settings)
        document = transcriber.transcribe(
            TranscribeInput(
                track_id=track.id,
                audio_path=audio_path,
                duration_sec=duration,
                language=track.language or "ru",
                sections=sections,
                text=text,
            ),
            settings=self.settings,
        )

        normalized = normalize_document(
            document,
            track_id=track.id,
            existing=existing,
            bump_version=True,
        )
        lrc_text = self._write_document(project_dir, track, normalized, existing=existing)
        edl_ref = self._sync_edl_subtitles(project_dir, track, normalized)
        manifest, outcome = self._update_manifest(
            user=user,
            workspace=workspace,
            project=project,
            track=track,
            document=normalized,
            edl=edl_ref,
            sync=sync,
        )
        return LyricsBundle(
            document=normalized,
            lrc=lrc_text,
            path=lyrics_json_rel_path(track.id),
            manifest=manifest,
            sync=outcome,
        )
