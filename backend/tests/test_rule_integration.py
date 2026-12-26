"""Tests for ML README 06: ML -> rule engine contract, isolation, confidence, and dedupe."""

import ast
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np
import pytest

from app import create_app
from app.extensions import db
from app.models import (
    Detection,
    Incident,
    Organisation,
    ProcessingJob,
    Rule,
    RuleVersion,
    Site,
    User,
    VideoAsset,
)
from app.rules.priority import TrackedDetection, evaluate_detections
from app.services.incidents import IncidentService
from app.services.rule_evaluation import RuleEvaluationService
from app.workers.video import VideoJobWorker

BACKEND_ROOT = Path(__file__).resolve().parents[1]
FULL_ZONE = {
    "polygon": [
        {"x": 0.0, "y": 0.0},
        {"x": 1.0, "y": 0.0},
        {"x": 1.0, "y": 1.0},
        {"x": 0.0, "y": 1.0},
    ]
}


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            imports.add(module)
            for alias in node.names:
                imports.add(f"{module}.{alias.name}" if module else alias.name)
    return imports


def _write_mp4(path: Path, *, fps: float = 1.0, frame_count: int = 10) -> Path:
    writer = cv2.VideoWriter(
        str(path),
        cv2.VideoWriter_fourcc(*"mp4v"),
        fps,
        (64, 64),
    )
    assert writer.isOpened()
    frame = np.zeros((64, 64, 3), dtype=np.uint8)
    try:
        for _ in range(frame_count):
            writer.write(frame)
    finally:
        writer.release()
    return path


@pytest.fixture
def integration_app(tmp_path: Path):
    app = create_app(
        {
            "FLASK_ENV": "test",
            "TESTING": True,
            "SECRET_KEY": "test-only-secret",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "MEDIA_ROOT": str(tmp_path / "media"),
        }
    )
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


def _setup_site_rule_and_actor(
    *,
    persistence_s: int = 2,
    cooldown_s: int = 60,
    priority: str = "low",
) -> tuple[Organisation, Site, User, Rule]:
    organisation = Organisation(name=f"ML Rule Org {uuid4()}")
    db.session.add(organisation)
    db.session.flush()
    site = Site(org_id=organisation.id, name="Perimeter", timezone="UTC")
    actor = User(
        org_id=organisation.id,
        email=f"operator-{uuid4()}@example.test",
        password_hash="test-hash",
        role="operator",
        is_active=True,
    )
    rule = Rule(
        org_id=organisation.id,
        site_id=site.id,
        name="Perimeter intrusion",
        event_type="restricted_zone_intrusion",
        zone_json=FULL_ZONE,
        persistence_s=persistence_s,
        cooldown_s=cooldown_s,
        priority=priority,
        enabled=True,
    )
    db.session.add_all([site, actor, rule])
    db.session.flush()
    db.session.add(
        RuleVersion(
            rule_id=rule.id,
            version=rule.version,
            snapshot_json={"id": str(rule.id), "version": rule.version},
        )
    )
    db.session.commit()
    return organisation, site, actor, rule


def _create_queued_asset_job(
    app,
    organisation: Organisation,
    site: Site,
    actor: User,
    video_path: Path,
) -> tuple[VideoAsset, ProcessingJob]:
    asset_id = uuid4()
    storage = app.extensions["evidence_storage"]
    video_bytes = video_path.read_bytes()
    storage_key = storage.save(
        BytesIO(video_bytes),
        media_id=f"{organisation.id}/{asset_id}",
        suffix="mp4",
    )
    asset = VideoAsset(
        id=asset_id,
        site_id=site.id,
        filename=f"{asset_id}.mp4",
        storage_key=storage_key,
        original_name=video_path.name,
        size_bytes=len(video_bytes),
        status="queued",
    )
    db.session.add(asset)
    db.session.flush()
    job = ProcessingJob(video_asset_id=asset.id, requested_by_user_id=actor.id)
    db.session.add(job)
    db.session.commit()
    return asset, job


def test_rule_engine_module_never_imports_yolo_or_detection_adapters() -> None:
    rule_modules = [
        BACKEND_ROOT / "app" / "rules" / "priority.py",
        BACKEND_ROOT / "app" / "services" / "rule_evaluation.py",
    ]
    forbidden = {"ultralytics", "cv2", "detection", "app.detection", "YoloDetector"}
    for module_path in rule_modules:
        imported = _imported_modules(module_path)
        assert not any(
            item == name or item.startswith(f"{name}.") or item.endswith(f".{name}")
            for item in imported
            for name in forbidden
        ), f"{module_path} unexpectedly imported ML module: {imported}"


def test_ml_detection_module_contains_no_incident_creation_code() -> None:
    detection_files = list((BACKEND_ROOT / "app" / "detection").glob("*.py"))
    assert detection_files
    forbidden_names = {
        "Incident",
        "IncidentService",
        "IncidentAction",
        "Evidence",
        "RuleEvaluationService",
        "rules",
        "incidents",
    }
    for file_path in detection_files:
        source = file_path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(file_path))
        imported = _imported_modules(file_path)
        assert not (imported & forbidden_names)
        referenced_names = {
            node.id for node in ast.walk(tree) if isinstance(node, ast.Name)
        } | {
            node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)
        }
        assert not (referenced_names & {"Incident", "IncidentService", "RuleEvaluationService"})


def test_rule_engine_consumes_tracked_detection_contract_and_handles_empty_list() -> None:
    rule = Rule(
        id=uuid4(),
        name="Zone A",
        event_type="restricted_zone_intrusion",
        zone_json=FULL_ZONE,
        persistence_s=2,
        cooldown_s=60,
        priority="low",
        enabled=True,
    )

    assert evaluate_detections(rule, []) == []

    detections: list[TrackedDetection] = [
        {
            "label": "vehicle",
            "confidence": 0.99,
            "bbox": {"x": 0.2, "y": 0.2, "w": 0.3, "h": 0.3},
            "frame_ts_s": 0.0,
            "tracker_id": "veh-1",
        },
        {
            "label": "person",
            "confidence": 0.30,
            "bbox": {"x": 0.2, "y": 0.2, "w": 0.1, "h": 0.2},
            "frame_ts_s": 1.0,
            "tracker_id": "person-1",
        },
        {
            "label": "person",
            "confidence": 0.35,
            "bbox": {"x": 0.22, "y": 0.2, "w": 0.1, "h": 0.2},
            "frame_ts_s": 4.0,
            "tracker_id": "person-1",
        },
    ]

    candidates = evaluate_detections(rule, detections)

    assert len(candidates) == 1
    assert candidates[0].tracker_id == "person-1"
    assert candidates[0].persistence_s == pytest.approx(3.0)
    assert candidates[0].priority == "high"
    assert "restricted zone" in candidates[0].priority_reason
    assert "persistence 3s" in candidates[0].priority_reason


def test_confidence_stored_on_detections_not_used_for_incident_priority(
    integration_app, tmp_path: Path,
) -> None:
    video_path = _write_mp4(tmp_path / "confidence.mp4", fps=1.0, frame_count=6)

    class _FixedConfidenceDetector:
        def __init__(self, confidence: float) -> None:
            self.confidence = confidence

        def detect(self, frame, frame_ts_s: float = 0.0):
            del frame
            if frame_ts_s in {0.0, 2.0, 4.0}:
                return [{
                    "label": "person",
                    "confidence": self.confidence,
                    "bbox": {"x1": 0.2, "y1": 0.2, "x2": 0.4, "y2": 0.6},
                    "tracker_id": "person-a",
                }]
            return []

    priorities = []
    reasons = []
    with integration_app.app_context():
        for idx, confidence_value in enumerate((0.26, 0.99)):
            organisation, site, actor, _rule = _setup_site_rule_and_actor(
                persistence_s=2, cooldown_s=60, priority="low",
            )
            asset, job = _create_queued_asset_job(
                integration_app, organisation, site, actor, video_path,
            )
            worker = VideoJobWorker(
                db.session,
                integration_app.extensions["evidence_storage"],
                sample_fps=1.0,
                worker_id=f"worker-conf-{idx}",
            )
            worker._detector_instance = _FixedConfidenceDetector(confidence_value)
            assert worker.run_once()

            stored_confidences = [
                float(row.confidence)
                for row in db.session.query(Detection)
                .filter_by(processing_job_id=job.id)
                .order_by(Detection.frame_ts_s)
                .all()
            ]
            assert stored_confidences == pytest.approx([confidence_value] * 3)

            incident = (
                db.session.query(Incident)
                .filter_by(video_asset_id=asset.id)
                .one()
            )
            assert incident.processing_job_id == job.id
            assert incident.model_id == job.model_id
            assert not hasattr(incident, "confidence")
            priorities.append(incident.priority)
            reasons.append(incident.priority_reason)

            # Human review can still label an automated false positive downstream.
            if idx == 0:
                labeled = IncidentService(db.session).label(
                    actor, incident, "false_positive", None, {site.id}, "127.0.0.1"
                )
                assert labeled.review_label == "false_positive"

    assert priorities == ["high", "high"]
    assert reasons[0] == reasons[1]


def test_deduplication_via_tracker_id_and_cooldown_produces_one_incident_per_track(
    integration_app, tmp_path: Path,
) -> None:
    video_path = _write_mp4(tmp_path / "cooldown.mp4", fps=1.0, frame_count=55)

    class _ReenteringTrackDetector:
        def detect(self, frame, frame_ts_s: float = 0.0):
            del frame
            # Same track leaves and re-enters within 60s cooldown (gap 32s <= 60s).
            if frame_ts_s in {2.0, 6.0, 38.0, 42.0}:
                return [{
                    "label": "person",
                    "confidence": 0.85,
                    "bbox": {"x1": 0.2, "y1": 0.2, "x2": 0.4, "y2": 0.6},
                    "tracker_id": "track-42",
                }]
            return []

    with integration_app.app_context():
        organisation, site, actor, _rule = _setup_site_rule_and_actor(
            persistence_s=2, cooldown_s=60, priority="medium",
        )
        asset, _job = _create_queued_asset_job(
            integration_app, organisation, site, actor, video_path,
        )
        worker = VideoJobWorker(
            db.session,
            integration_app.extensions["evidence_storage"],
            sample_fps=1.0,
            worker_id="worker-cooldown",
        )
        worker._detector_instance = _ReenteringTrackDetector()
        assert worker.run_once()

        incidents = db.session.query(Incident).filter_by(video_asset_id=asset.id).all()
        assert len(incidents) == 1

        # Re-running rule evaluation for the same asset does not duplicate the incident.
        rerun = RuleEvaluationService(db.session).evaluate_asset(actor, {site.id}, asset.id)
        assert len(rerun) == 1
        assert rerun[0]["created"] is False
        assert db.session.query(Incident).filter_by(video_asset_id=asset.id).count() == 1


def test_whitespace_tracker_id_is_treated_as_untracked() -> None:
    rule = Rule(
        id=uuid4(),
        name="Zone A",
        event_type="restricted_zone_intrusion",
        zone_json=FULL_ZONE,
        persistence_s=1,
        cooldown_s=0,
        priority="low",
        enabled=True,
    )
    detections: list[TrackedDetection] = [
        {
            "label": "person",
            "confidence": 0.8,
            "bbox": {"x": 0.05, "y": 0.05, "w": 0.1, "h": 0.1},
            "frame_ts_s": 0.0,
            "tracker_id": "   ",
        },
        {
            "label": "person",
            "confidence": 0.8,
            "bbox": {"x": 0.7, "y": 0.7, "w": 0.1, "h": 0.1},
            "frame_ts_s": 1.5,
            "tracker_id": "   ",
        },
    ]

    # Non-overlapping untracked detections should not merge into one candidate.
    assert evaluate_detections(rule, detections) == []


def test_empty_detector_output_completes_job_with_zero_incidents(
    integration_app, tmp_path: Path,
) -> None:
    video_path = _write_mp4(tmp_path / "empty.mp4", fps=2.0, frame_count=4)
    with integration_app.app_context():
        organisation, site, actor, _rule = _setup_site_rule_and_actor()
        asset, job = _create_queued_asset_job(
            integration_app, organisation, site, actor, video_path,
        )
        worker = VideoJobWorker(
            db.session,
            integration_app.extensions["evidence_storage"],
            detector_backend="stub",
            sample_fps=2.0,
            worker_id="worker-empty-detections",
        )
        assert worker.run_once()
        db.session.refresh(job)
        db.session.refresh(asset)
        assert job.status == "completed"
        assert asset.status == "ready"
        assert db.session.query(Detection).filter_by(video_asset_id=asset.id).count() == 0
        assert db.session.query(Incident).filter_by(video_asset_id=asset.id).count() == 0


def test_cooldown_elapsed_allows_second_candidate_for_same_track() -> None:
    rule = Rule(
        id=uuid4(),
        name="Zone A",
        event_type="restricted_zone_intrusion",
        zone_json=FULL_ZONE,
        persistence_s=2,
        cooldown_s=60,
        priority="low",
        enabled=True,
    )
    detections: list[TrackedDetection] = [
        {
            "label": "person",
            "confidence": 0.9,
            "bbox": {"x": 0.2, "y": 0.2, "w": 0.1, "h": 0.2},
            "frame_ts_s": 0.0,
            "tracker_id": "t-1",
        },
        {
            "label": "person",
            "confidence": 0.9,
            "bbox": {"x": 0.2, "y": 0.2, "w": 0.1, "h": 0.2},
            "frame_ts_s": 3.0,
            "tracker_id": "t-1",
        },
        # Gap of 65s > cooldown_s=60s starts a new qualifying batch.
        {
            "label": "person",
            "confidence": 0.9,
            "bbox": {"x": 0.2, "y": 0.2, "w": 0.1, "h": 0.2},
            "frame_ts_s": 68.0,
            "tracker_id": "t-1",
        },
        {
            "label": "person",
            "confidence": 0.9,
            "bbox": {"x": 0.2, "y": 0.2, "w": 0.1, "h": 0.2},
            "frame_ts_s": 71.0,
            "tracker_id": "t-1",
        },
    ]

    candidates = evaluate_detections(rule, detections)

    assert len(candidates) == 2
    assert [(c.start_s, c.end_s) for c in candidates] == [(0.0, 3.0), (68.0, 71.0)]
