from __future__ import annotations

import os
import shutil
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analysis.classify import get_classifier
from app.analysis.key_detect import NOTE_NAMES
from app.config import Settings
from app.contracts import (
    AssetKind,
    GenreInfo,
    KeyInfo,
    MoodInfo,
    TrackAnalysis,
    TrackAnalysisRef,
    TrackSummary,
)
from app.contracts.project import ProjectManifest, ensure_relative_path
from app.db.models import Asset, Job, Project, Track, User, Workspace
from app.jobs.runtime import JobRuntime
from app.jobs.service import active_job_for_track, create_job, job_dict
from app.projects.service import ProjectService, SyncOutcome, read_manifest
from app.utils.time import iso_utc

CATEGORIES = {"beats", "first_vocal", "releases"}


class TrackNotFound(LookupError):
    pass


class TrackValidationError(ValueError):
    pass


class AnalysisNotFound(LookupError):
    pass


def analysis_project_rel_path(track_id: str) -> str:
    return f"tracks/{track_id}/track_analysis.json"


def analysis_version_for(analysis: TrackAnalysis) -> str:
    classifier = analysis.models.genre or "heuristic-v1"
    return f"builtin-1+{classifier}"


def key_string(track: Track) -> str | None:
    if track.key_note and track.key_mode:
        return f"{track.key_note} {track.key_mode}"
    return None


def manifest_track_summary(track: Track) -> TrackSummary:
    return TrackSummary(
        asset_id=track.asset_id,
        title=track.title,
        artist=track.artist,
        category=track.category,
        bpm=track.bpm if track.bpm and track.bpm > 0 else None,
        key=key_string(track),
        genre=track.genre,
        mood=track.mood,
        language=track.language,
        duration_sec=max(0.0, track.duration_sec or 0.0),
    )


def track_summary(track: Track, *, active_job: Job | None = None) -> dict[str, Any]:
    return {
        "id": track.id,
        "project_id": track.project_id,
        "asset_id": track.asset_id,
        "title": track.title,
        "artist": track.artist,
        "category": track.category,
        "bpm": track.bpm,
        "key_note": track.key_note,
        "key_mode": track.key_mode,
        "genre": track.genre,
        "mood": track.mood,
        "language": track.language,
        "duration_sec": track.duration_sec,
        "analysis_version": track.analysis_version,
        "analysis_revision": track.analysis_revision,
        "analysis_path": track.analysis_path,
        "has_analysis": track.analysis_json is not None,
        "active_job": job_dict(active_job) if active_job is not None else None,
        "created_at": iso_utc(track.created_at),
        "updated_at": iso_utc(track.updated_at),
    }


def track_detail(
    track: Track,
    *,
    analysis: TrackAnalysis | dict[str, Any] | None = None,
    active_job: Job | None = None,
) -> dict[str, Any]:
    payload = track_summary(track, active_job=active_job)
    if analysis is None and track.analysis_json is not None:
        try:
            analysis = TrackAnalysis.model_validate(track.analysis_json)
        except ValidationError:
            analysis = None
    if isinstance(analysis, TrackAnalysis):
        payload["analysis"] = analysis.model_dump(mode="json")
    elif isinstance(analysis, dict):
        payload["analysis"] = analysis
    else:
        payload["analysis"] = None
    return payload


def _clean_optional(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _validate_category(value: str | None) -> str | None:
    cleaned = _clean_optional(value)
    if cleaned is not None and cleaned not in CATEGORIES:
        allowed = ", ".join(sorted(CATEGORIES))
        raise TrackValidationError(f"Недопустимая категория трека: {cleaned} (доступно: {allowed})")
    return cleaned


def _write_analysis_file(
    project_dir: Path,
    track_id: str,
    analysis: TrackAnalysis,
    *,
    revision: int,
    target_rel: str | None = None,
) -> str:
    rel = target_rel or analysis_project_rel_path(track_id)
    target = project_dir / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file() and revision > 1:
        backup = target.parent / f"track_analysis.v{revision - 1}.json"
        shutil.copy2(target, backup)
    tmp = target.with_name(f"{target.name}.tmp")
    tmp.write_text(analysis.model_dump_json(indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, target)
    return rel


class TrackService:
    def __init__(
        self,
        *,
        db: Session,
        settings: Settings,
        projects: ProjectService,
        runtime: JobRuntime | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.projects = projects
        self.runtime = runtime

    # ------------------------------------------------------------------ queries
    def _project_dir(self, user_id: str, project_id: str) -> Path:
        return self.projects.project_dir(user_id, project_id)

    def list_tracks(self, project: Project) -> list[Track]:
        return list(
            self.db.scalars(
                select(Track)
                .where(Track.project_id == project.id)
                .order_by(Track.created_at.asc(), Track.id.asc())
            )
        )

    def _owned_track(
        self, workspace: Workspace, track_id: str, project: Project | None = None
    ) -> tuple[Track, Project]:
        track = self.db.get(Track, track_id)
        if track is None:
            raise TrackNotFound(track_id)
        if project is not None:
            if track.project_id != project.id:
                raise TrackNotFound(track_id)
            return track, project
        owner = self.db.get(Project, track.project_id)
        if owner is None or owner.deleted_at is not None or owner.workspace_id != workspace.id:
            raise TrackNotFound(track_id)
        return track, owner

    def get_track(
        self, workspace: Workspace, track_id: str, project: Project | None = None
    ) -> tuple[Track, Project]:
        return self._owned_track(workspace, track_id, project)

    def get_manifest(self, user_id: str, project_id: str) -> ProjectManifest:
        return read_manifest(self._project_dir(user_id, project_id))

    @staticmethod
    def active_track_id(manifest: ProjectManifest, tracks: list[Track]) -> str | None:
        if manifest.analysis is not None:
            for track in tracks:
                if track.id == manifest.analysis.track_id:
                    return track.id
        if manifest.track is not None:
            for track in tracks:
                if track.asset_id == manifest.track.asset_id:
                    return track.id
        return None

    # ------------------------------------------------------------------ create
    def _manifest_activate(self, track: Track) -> Callable[[ProjectManifest], bool]:
        def _mutate(manifest: ProjectManifest) -> bool:
            manifest.track = manifest_track_summary(track)
            if track.analysis_json is not None and track.analysis_path:
                manifest.analysis = TrackAnalysisRef(
                    track_id=track.id,
                    path=track.analysis_path,
                    version=max(1, track.analysis_revision),
                    analysis_version=track.analysis_version,
                )
            else:
                manifest.analysis = None
            return True

        return _mutate

    def create_track(
        self,
        *,
        user: User,
        workspace: Workspace,
        project: Project,
        asset_id: str,
        title: str | None = None,
        artist: str | None = None,
        category: str | None = None,
        sync: bool = True,
    ) -> tuple[Track, bool, ProjectManifest, SyncOutcome | None]:
        asset = self.db.get(Asset, asset_id)
        if asset is None or asset.project_id != project.id:
            raise TrackValidationError("Аудиофайл не найден в проекте")
        if asset.kind != AssetKind.AUDIO.value:
            raise TrackValidationError("Трек можно создать только из аудиофайла")
        audio_path = self.settings.workspace_root / asset.local_path
        if not audio_path.is_file():
            raise TrackValidationError("Локальный файл ассета отсутствует — загрузите его повторно")

        clean_category = _validate_category(category)
        clean_title = _clean_optional(title)
        if clean_title is not None and len(clean_title) > 255:
            raise TrackValidationError("Название трека слишком длинное (максимум 255)")
        clean_artist = _clean_optional(artist)
        if clean_artist is not None and len(clean_artist) > 255:
            raise TrackValidationError("Имя исполнителя слишком длинное (максимум 255)")

        existing = self.db.scalar(
            select(Track)
            .where(Track.project_id == project.id, Track.asset_id == asset.id)
            .order_by(Track.created_at.asc(), Track.id.asc())
        )
        if existing is not None:
            if clean_title is not None:
                existing.title = clean_title
            if clean_artist is not None:
                existing.artist = clean_artist
            if category is not None:
                existing.category = clean_category
            self.db.commit()
            outcome, manifest = self.projects.mutate_manifest(
                user=user,
                workspace=workspace,
                project=project,
                mutate=self._manifest_activate(existing),
                sync=sync,
            )
            return existing, False, manifest, outcome

        if clean_title is None:
            clean_title = Path(asset.original_name or "track").stem[:255] or "Трек"
        track = Track(
            id=str(uuid.uuid4()),
            project_id=project.id,
            asset_id=asset.id,
            title=clean_title,
            artist=clean_artist or "",
            category=clean_category,
            duration_sec=asset.duration_sec or 0.0,
        )
        self.db.add(track)
        self.db.commit()
        self.db.refresh(track)

        outcome, manifest = self.projects.mutate_manifest(
            user=user,
            workspace=workspace,
            project=project,
            mutate=self._manifest_activate(track),
            sync=sync,
        )
        return track, True, manifest, outcome

    # ------------------------------------------------------------------ analyze
    def start_analysis(
        self,
        *,
        project: Project,
        track: Track,
        runtime: JobRuntime | None = None,
        classifier: str | None = None,
        activate: bool = True,
    ) -> Job:
        resolved_runtime = runtime or self.runtime
        if resolved_runtime is None:
            raise RuntimeError("JobRuntime is not configured")
        active = active_job_for_track(self.db, project.id, track.id)
        if active is not None:
            return active
        chosen = (classifier or self.settings.genre_classifier or "heuristic").strip()
        try:
            get_classifier(chosen)
        except ValueError as exc:
            raise TrackValidationError(f"Неизвестный классификатор: {chosen}") from exc
        job = create_job(
            self.db,
            job_type="analyze_track",
            project_id=project.id,
            payload={"track_id": track.id, "classifier": chosen, "activate": activate},
        )
        project.status = "analyzing"
        self.db.commit()
        resolved_runtime.submit(job.id, job.type)
        self.db.refresh(job)
        return job

    def analysis_bundle(
        self, *, user: User, project: Project, track: Track
    ) -> tuple[TrackAnalysis, str, int, str | None]:
        project_dir = self._project_dir(user.id, project.id)
        rel = track.analysis_path or analysis_project_rel_path(track.id)
        try:
            rel = ensure_relative_path(rel)
        except ValueError as exc:
            raise AnalysisNotFound("Некорректный путь track_analysis.json") from exc
        file_path = project_dir / rel

        if track.analysis_json is not None:
            try:
                analysis = TrackAnalysis.model_validate(track.analysis_json)
            except ValidationError:
                analysis = None
            if analysis is not None:
                if analysis.track_id != track.id:
                    analysis = analysis.model_copy(update={"track_id": track.id})
                if not file_path.is_file():
                    file_path.parent.mkdir(parents=True, exist_ok=True)
                    file_path.write_text(
                        analysis.model_dump_json(indent=2) + "\n", encoding="utf-8"
                    )
                version = track.analysis_version or analysis_version_for(analysis)
                return analysis, rel, max(1, track.analysis_revision), version

        if file_path.is_file():
            try:
                analysis = TrackAnalysis.model_validate_json(
                    file_path.read_text(encoding="utf-8")
                )
            except (OSError, ValidationError) as exc:
                raise AnalysisNotFound("Файл track_analysis.json повреждён") from exc
            if analysis.track_id != track.id:
                raise AnalysisNotFound("track_analysis.json относится к другому треку")
            track.analysis_json = analysis.model_dump(mode="json")
            track.analysis_path = rel
            if track.analysis_revision <= 0:
                track.analysis_revision = 1
            if not track.analysis_version:
                track.analysis_version = analysis_version_for(analysis)
            self._apply_analysis_columns(track, analysis)
            self.db.commit()
            return analysis, rel, track.analysis_revision, track.analysis_version

        raise AnalysisNotFound("Анализ трека ещё не выполнен")

    # ------------------------------------------------------------------ persistence
    @staticmethod
    def _apply_analysis_columns(track: Track, analysis: TrackAnalysis) -> None:
        track.duration_sec = analysis.duration_sec
        track.bpm = analysis.bpm
        track.key_note = analysis.key.note if analysis.key else None
        track.key_mode = analysis.key.mode if analysis.key else None
        track.genre = analysis.genre.label if analysis.genre else None
        track.mood = analysis.mood.label if analysis.mood else None

    def save_analysis_result(
        self,
        *,
        user: User,
        workspace: Workspace,
        project: Project,
        track: Track,
        analysis: TrackAnalysis,
        activate: bool = True,
    ) -> TrackAnalysisRef:
        project_dir = self._project_dir(user.id, project.id)
        revision = max(1, track.analysis_revision) + 1 if track.analysis_json else 1
        rel = analysis_project_rel_path(track.id)
        _write_analysis_file(project_dir, track.id, analysis, revision=revision)
        version = analysis_version_for(analysis)
        track.analysis_json = analysis.model_dump(mode="json")
        track.analysis_version = version
        track.analysis_revision = revision
        track.analysis_path = rel
        self._apply_analysis_columns(track, analysis)
        self.db.commit()

        ref = TrackAnalysisRef(
            track_id=track.id, path=rel, version=revision, analysis_version=version
        )
        if activate:

            def _mutate(manifest: ProjectManifest) -> bool:
                manifest.track = manifest_track_summary(track)
                manifest.analysis = ref
                return True

            self.projects.mutate_manifest(
                user=user, workspace=workspace, project=project, mutate=_mutate
            )
        return ref

    # ------------------------------------------------------------------ edit
    @staticmethod
    def _validated_fields(fields: dict[str, Any]) -> dict[str, Any]:
        cleaned: dict[str, Any] = {}
        if "title" in fields:
            title = _clean_optional(fields["title"])
            if title is None:
                raise TrackValidationError("Название трека не может быть пустым")
            if len(title) > 255:
                raise TrackValidationError("Название трека слишком длинное (максимум 255)")
            cleaned["title"] = title
        if "artist" in fields:
            artist = _clean_optional(fields["artist"]) or ""
            if len(artist) > 255:
                raise TrackValidationError("Имя исполнителя слишком длинное (максимум 255)")
            cleaned["artist"] = artist
        if "category" in fields:
            cleaned["category"] = _validate_category(fields["category"])
        if "language" in fields:
            language = _clean_optional(fields["language"])
            if language is not None and len(language) > 16:
                raise TrackValidationError("Код языка слишком длинный (максимум 16)")
            cleaned["language"] = language
        if "bpm" in fields:
            bpm = fields["bpm"]
            if bpm is None:
                raise TrackValidationError("BPM не может быть пустым")
            bpm = float(bpm)
            if not 20.0 <= bpm <= 400.0:
                raise TrackValidationError("BPM должен быть в диапазоне 20–400")
            cleaned["bpm"] = bpm
        if "key_note" in fields:
            note = _clean_optional(fields["key_note"])
            if note is not None and note not in NOTE_NAMES:
                raise TrackValidationError(f"Недопустимая нота: {note}")
            cleaned["key_note"] = note
        if "key_mode" in fields:
            mode = _clean_optional(fields["key_mode"])
            if mode is not None:
                mode = mode.lower()
                if mode not in ("major", "minor"):
                    raise TrackValidationError("Лад должен быть major или minor")
            cleaned["key_mode"] = mode
        for name in ("genre", "mood"):
            if name in fields:
                value = _clean_optional(fields[name])
                if value is not None and len(value) > 64:
                    raise TrackValidationError(f"Поле {name} слишком длинное (максимум 64)")
                cleaned[name] = value
        return cleaned

    def update_track(
        self,
        *,
        user: User,
        workspace: Workspace,
        project: Project,
        track: Track,
        fields: dict[str, Any],
        sync: bool = True,
    ) -> tuple[ProjectManifest, SyncOutcome | None]:
        cleaned = self._validated_fields(fields)
        if not cleaned:
            return self.get_manifest(user.id, project.id), None

        new_note = cleaned.get("key_note", track.key_note)
        new_mode = cleaned.get("key_mode", track.key_mode)
        if (new_note is None) != (new_mode is None):
            raise TrackValidationError("Укажите и ноту, и лад (major/minor) либо очистите оба поля")

        for name in ("title", "artist", "category", "language", "bpm"):
            if name in cleaned:
                setattr(track, name, cleaned[name])
        if "key_note" in cleaned:
            track.key_note = new_note
        if "key_mode" in cleaned:
            track.key_mode = new_mode
        if "genre" in cleaned:
            track.genre = cleaned["genre"]
        if "mood" in cleaned:
            track.mood = cleaned["mood"]

        analysis: TrackAnalysis | None = None
        if track.analysis_json is not None:
            try:
                analysis = TrackAnalysis.model_validate(track.analysis_json)
            except ValidationError:
                analysis = None

        if analysis is not None:
            if "bpm" in cleaned and cleaned["bpm"] is not None:
                analysis.bpm = cleaned["bpm"]
            if "key_note" in cleaned or "key_mode" in cleaned:
                if new_note is None or new_mode is None:
                    analysis.key = None
                elif (
                    analysis.key is not None
                    and analysis.key.note == new_note
                    and analysis.key.mode == new_mode
                ):
                    pass
                else:
                    analysis.key = KeyInfo(note=new_note, mode=new_mode, confidence=1.0)
            if "genre" in cleaned:
                label = cleaned["genre"]
                if label is None:
                    analysis.genre = None
                elif analysis.genre is not None and analysis.genre.label == label:
                    pass
                else:
                    alternatives = (
                        [(name, prob) for name, prob in analysis.genre.alternatives if name != label][:3]
                        if analysis.genre is not None
                        else []
                    )
                    analysis.genre = GenreInfo(
                        label=label, confidence=1.0, alternatives=alternatives
                    )
            if "mood" in cleaned:
                label = cleaned["mood"]
                if label is None:
                    analysis.mood = None
                elif analysis.mood is not None and analysis.mood.label == label:
                    pass
                else:
                    tags = [label]
                    if analysis.mood is not None:
                        tags.extend(tag for tag in analysis.mood.tags if tag != label)
                    analysis.mood = MoodInfo(label=label, confidence=1.0, tags=tags[:4])

            project_dir = self._project_dir(user.id, project.id)
            revision = max(1, track.analysis_revision) + 1
            rel = track.analysis_path or analysis_project_rel_path(track.id)
            try:
                rel = ensure_relative_path(rel)
            except ValueError:
                rel = analysis_project_rel_path(track.id)
            _write_analysis_file(
                project_dir, track.id, analysis, revision=revision, target_rel=rel
            )
            track.analysis_json = analysis.model_dump(mode="json")
            track.analysis_revision = revision
            track.analysis_path = rel
        self.db.commit()

        manifest = self.get_manifest(user.id, project.id)
        is_active = manifest.track is None or manifest.track.asset_id == track.asset_id
        outcome: SyncOutcome | None = None
        if is_active:

            def _mutate(current: ProjectManifest) -> bool:
                current.track = manifest_track_summary(track)
                if track.analysis_json is not None and track.analysis_path:
                    current.analysis = TrackAnalysisRef(
                        track_id=track.id,
                        path=track.analysis_path,
                        version=max(1, track.analysis_revision),
                        analysis_version=track.analysis_version,
                    )
                else:
                    current.analysis = None
                return True

            outcome, manifest = self.projects.mutate_manifest(
                user=user, workspace=workspace, project=project, mutate=_mutate, sync=sync
            )
        return manifest, outcome
