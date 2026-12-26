"""Append-only file registry and provenance resolution for detector versions."""

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class ModelRegistry:
    def __init__(self, registry_path: Path | None = None) -> None:
        self.root = Path(__file__).resolve().parents[2]
        self.models_root = self.root / "ml" / "models"
        self.path = registry_path or self.models_root / "registry.json"

    def entries(self) -> list[dict[str, Any]]:
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError("Model registry is unavailable or invalid") from exc
        entries = payload.get("models") if isinstance(payload, dict) else None
        if not isinstance(entries, list):
            raise RuntimeError("Model registry must contain a models array")
        identifiers = [entry.get("id") for entry in entries if isinstance(entry, dict)]
        if len(identifiers) != len(entries) or len(set(identifiers)) != len(identifiers):
            raise RuntimeError("Model registry contains invalid or duplicate model IDs")
        return entries

    def get(self, model_id: str) -> dict[str, Any]:
        for entry in self.entries():
            if entry["id"] == model_id:
                return entry
        raise RuntimeError("Model ID is not present in the registry")

    def resolve_active(self, backend: str, model_path: str | None) -> str:
        if backend == "stub":
            entry = self.get("stub-v1")
            if entry.get("format") != "stub":
                raise RuntimeError("The registered stub model entry is invalid")
            return "stub-v1"
        if backend != "yolo" or not model_path:
            raise RuntimeError("Active detector configuration is incomplete")

        path = self._model_path(model_path)
        if not path.exists() or not (path.is_file() or path.is_dir()):
            raise RuntimeError("Configured model file is unavailable")
        digest = self.content_sha256(path)
        relative_path = path.relative_to(self.root).as_posix()
        for entry in self.entries():
            if entry.get("path") != relative_path:
                continue
            if entry.get("sha256") != digest:
                raise RuntimeError("Registered model contents changed; add a new versioned registry entry")
            self._require_eval_report(entry)
            return entry["id"]
        raise RuntimeError("Configured model is not registered; register it with a completed evaluation report")

    def model_spec(self, model_id: str) -> dict[str, Any]:
        entry = self.get(model_id)
        if entry.get("format") == "stub":
            return entry
        if entry.get("provenance_status") == "unknown":
            raise RuntimeError("This legacy processing job has unknown model provenance")
        path_value = entry.get("path")
        if not isinstance(path_value, str) or not path_value.strip():
            raise RuntimeError("Registered model path is missing")
        path = self._model_path(path_value)
        if not path.exists() or self.content_sha256(path) != entry.get("sha256"):
            raise RuntimeError("Registered model is missing or has changed")
        self._require_eval_report(entry)
        return {**entry, "resolved_path": str(path)}

    def register(self, *, model_id: str, path_value: str, model_format: str,
                 source: str, eval_report: str) -> dict[str, Any]:
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*-v[1-9][0-9]*", model_id):
            raise ValueError("Model ID must use <architecture>-<source>-v<n> format")
        if model_format not in {"onnx", "pt", "openvino"}:
            raise ValueError("Model format must be onnx, pt, or openvino")
        if not source.strip():
            raise ValueError("Model source is required")
        if any(entry["id"] == model_id for entry in self.entries()):
            raise ValueError("Model IDs are append-only and cannot be replaced")
        path = self._model_path(path_value)
        if not path.exists() or not (path.is_file() or path.is_dir()):
            raise ValueError("Model path must point to a local model file or OpenVINO directory")
        if any(entry.get("path") == path.relative_to(self.root).as_posix() for entry in self.entries()):
            raise ValueError("A registered model path cannot be reused; add a new model file path")
        report_path = self._local_path(eval_report)
        if not report_path.is_file():
            raise ValueError("A completed evaluation report is required")
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if not report.get("dataset", {}).get("dvc_hash"):
            raise ValueError("Evaluation report must include its dataset DVC hash")
        if report.get("report_use", {}).get("status") != "internal_only":
            raise ValueError("Evaluation report must be marked internal_only")
        reported_model = report.get("method", {}).get("model_path")
        if not isinstance(reported_model, str) or Path(reported_model).name != path.name:
            raise ValueError("Evaluation report must identify the registered model file")
        entry = {
            "id": model_id,
            "path": path.relative_to(self.root).as_posix(),
            "format": model_format,
            "source": source.strip(),
            "created_at": datetime.now(timezone.utc).date().isoformat(),
            "eval_report": report_path.relative_to(self.root).as_posix(),
            "sha256": self.content_sha256(path),
            "provenance_status": "recorded",
        }
        payload = {"models": [*self.entries(), entry]}
        self._write_append(payload)
        return entry

    @staticmethod
    def content_sha256(path: Path) -> str:
        digest = hashlib.sha256()
        files = [path] if path.is_file() else sorted(item for item in path.rglob("*") if item.is_file())
        if not files:
            raise ValueError("Model directory contains no files")
        for item in files:
            if path.is_dir():
                digest.update(item.relative_to(path).as_posix().encode("utf-8"))
            with item.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
        return digest.hexdigest()

    def _model_path(self, value: str) -> Path:
        path = self._local_path(value)
        try:
            path.relative_to(self.models_root.resolve())
        except ValueError as exc:
            raise ValueError("Model files must be stored under ml/models") from exc
        return path

    def _local_path(self, value: str) -> Path:
        candidate = Path(value).expanduser()
        path = candidate.resolve() if candidate.is_absolute() else (self.root / candidate).resolve()
        try:
            path.relative_to(self.root.resolve())
        except ValueError as exc:
            raise ValueError("Registry paths must stay inside the backend directory") from exc
        return path

    def _require_eval_report(self, entry: dict[str, Any]) -> None:
        value = entry.get("eval_report")
        if not isinstance(value, str) or not value.strip():
            raise RuntimeError("Registered non-stub model has no evaluation report")
        report_path = self._local_path(value)
        if not report_path.is_file():
            raise RuntimeError("Registered model evaluation report is unavailable")
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError("Registered model evaluation report is invalid") from exc
        if not report.get("dataset", {}).get("dvc_hash"):
            raise RuntimeError("Registered model evaluation report has no dataset DVC hash")
        if report.get("report_use", {}).get("status") != "internal_only":
            raise RuntimeError("Registered model evaluation report has an invalid review status")
        reported_model = report.get("method", {}).get("model_path")
        model_path = entry.get("path")
        if (not isinstance(reported_model, str) or not isinstance(model_path, str)
                or Path(reported_model).name != Path(model_path).name):
            raise RuntimeError("Registered model evaluation report does not match the model file")

    def _write_append(self, payload: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary_name = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", newline="\n", delete=False,
                dir=self.path.parent, prefix="registry-", suffix=".tmp",
            ) as temporary:
                temporary_name = temporary.name
                json.dump(payload, temporary, indent=2, sort_keys=True)
                temporary.write("\n")
                temporary.flush()
                os.fsync(temporary.fileno())
            os.replace(temporary_name, self.path)
        finally:
            if temporary_name and os.path.exists(temporary_name):
                os.unlink(temporary_name)
