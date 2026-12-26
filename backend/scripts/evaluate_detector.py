"""Offline evaluation on explicitly labelled recorded-video frames.

Manifest format is documented in README-08-detector-evaluation.md. Reports are
local research artifacts and are not consumed by the product API.
"""

import argparse
import json
import sys
import time
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import cv2

from app.detection.adapters import YoloDetector, normalize_label


def _box(value: dict) -> tuple[float, float, float, float]:
    try:
        coordinates = tuple(float(value[key]) for key in ("x1", "y1", "x2", "y2"))
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Each annotation bbox needs normalized x1, y1, x2, y2 values") from exc
    x1, y1, x2, y2 = coordinates
    if not (0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1):
        raise ValueError("Annotation boxes must be ordered coordinates in the 0–1 range")
    return coordinates


def _iou(left: tuple[float, float, float, float],
         right: tuple[float, float, float, float]) -> float:
    x1, y1 = max(left[0], right[0]), max(left[1], right[1])
    x2, y2 = min(left[2], right[2]), min(left[3], right[3])
    intersection = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    area_left = (left[2] - left[0]) * (left[3] - left[1])
    area_right = (right[2] - right[0]) * (right[3] - right[1])
    union = area_left + area_right - intersection
    return intersection / union if union else 0.0


def _normalise_annotations(annotations: list[dict]) -> list[dict]:
    result = []
    for annotation in annotations:
        label = normalize_label(annotation.get("label", ""))
        if label is None:
            raise ValueError(f"Unknown ground-truth class: {annotation.get('label')!r}")
        result.append({"label": label, "bbox": _box(annotation.get("bbox", {}))})
    return result


def score_frame(ground_truth: list[dict], predictions: list[dict], iou_threshold: float) -> dict:
    """Greedy IoU matching, independent of class, with label confusion counts."""
    overlaps = []
    for gt_index, gt in enumerate(ground_truth):
        for pred_index, prediction in enumerate(predictions):
            overlap = _iou(gt["bbox"], _box(prediction["bbox"]))
            if overlap >= iou_threshold:
                overlaps.append((overlap, gt_index, pred_index))
    overlaps.sort(reverse=True)
    matched_gt: set[int] = set()
    matched_predictions: set[int] = set()
    misclassified_gt: set[int] = set()
    confusion: Counter[tuple[str, str]] = Counter()
    for _overlap, gt_index, pred_index in overlaps:
        if gt_index in matched_gt or pred_index in matched_predictions:
            continue
        matched_gt.add(gt_index)
        matched_predictions.add(pred_index)
        confusion[(ground_truth[gt_index]["label"], predictions[pred_index]["label"])] += 1
        if ground_truth[gt_index]["label"] != predictions[pred_index]["label"]:
            misclassified_gt.add(gt_index)

    counts: dict[str, Counter] = defaultdict(Counter)
    for gt_index, gt in enumerate(ground_truth):
        if gt_index not in matched_gt:
            counts[gt["label"]]["false_negative"] += 1
    for pred_index, prediction in enumerate(predictions):
        if pred_index not in matched_predictions:
            counts[prediction["label"]]["false_positive"] += 1
    for (actual, predicted), amount in confusion.items():
        if actual == predicted:
            counts[actual]["true_positive"] += amount
        else:
            counts[actual]["false_negative"] += amount
            counts[predicted]["false_positive"] += amount
    missed_indices = (set(range(len(ground_truth))) - matched_gt) | misclassified_gt
    missed = [ground_truth[index]["label"] for index in sorted(missed_indices)]
    return {"counts": counts, "confusion": confusion, "missed_labels": missed}


def _load_manifest(path: Path) -> dict:
    manifest = json.loads(path.read_text(encoding="utf-8"))
    for field in ("dataset_name", "permission", "labeling_method"):
        if not isinstance(manifest.get(field), str) or not manifest[field].strip():
            raise ValueError(f"Manifest field {field!r} is required")
    source_type = manifest.get("source_type", "public")
    if source_type not in {"public", "synthetic", "customer"}:
        raise ValueError("source_type must be public, synthetic, or customer")
    manifest["source_type"] = source_type
    for field in ("purpose", "retention_until", "deletion_process", "storage_reference"):
        if not isinstance(manifest.get(field), str) or not manifest[field].strip():
            raise ValueError(f"Manifest field {field!r} is required")
    if source_type == "customer":
        for field in ("permission_document", "site_owner", "integrator", "permission_signed_at"):
            if not isinstance(manifest.get(field), str) or not manifest[field].strip():
                raise ValueError(f"Customer footage requires manifest field {field!r}")
        if manifest.get("training_consent") is not False:
            raise ValueError("Customer footage is evaluation-only; separate training consent is required")
    if not isinstance(manifest.get("dataset_version"), str) or not manifest["dataset_version"].strip():
        raise ValueError("Manifest field 'dataset_version' is required (DVC revision or equivalent)")
    dvc_hash = manifest.get("dvc_hash")
    if not isinstance(dvc_hash, str) or not re.fullmatch(r"(?:[0-9a-fA-F]{32}|[0-9a-fA-F]{64})(?:\.dir)?", dvc_hash):
        raise ValueError("Manifest field 'dvc_hash' must be a DVC MD5/SHA-256 content hash")
    if not isinstance(manifest.get("labels_reference"), str) or not manifest["labels_reference"].strip():
        raise ValueError("Manifest field 'labels_reference' is required")
    manifest.setdefault("site_context", manifest["dataset_name"])
    if not isinstance(manifest["site_context"], str) or not manifest["site_context"].strip():
        raise ValueError("Manifest field 'site_context' must be a non-empty string")
    frames = manifest.get("frames")
    if not isinstance(frames, list) or not frames:
        raise ValueError("Manifest must include at least one labelled frame")
    seen: set[int] = set()
    for frame in frames:
        index = frame.get("frame_index")
        if not isinstance(index, int) or index < 0 or index in seen:
            raise ValueError("Each frame_index must be a unique non-negative integer")
        seen.add(index)
        if not isinstance(frame.get("annotations"), list):
            raise ValueError("Each frame requires an annotations list; use [] for reviewed empty frames")
        frame["annotations"] = _normalise_annotations(frame["annotations"])
    return manifest


def evaluate(video_path: Path, manifest: dict, detector: YoloDetector,
             iou_threshold: float, *, include_per_frame: bool = False,
             model_path: str | None = None) -> dict:
    frame_specs = {frame["frame_index"]: frame["annotations"] for frame in manifest["frames"]}
    labels = {annotation["label"] for annotations in frame_specs.values() for annotation in annotations}
    labels.update({"person", "vehicle", "other"})
    counts: dict[str, Counter] = defaultdict(Counter)
    confusion: Counter[tuple[str, str]] = Counter()
    missed_frames = []
    per_frame = []
    inference_seconds = 0.0
    decoded_frames = 0
    inference_calls = 0
    end_to_end_started = time.perf_counter()
    capture = cv2.VideoCapture(str(video_path))
    try:
        if not capture.isOpened():
            raise ValueError("Video could not be opened")
        frame_index = 0
        while True:
            ok, frame = capture.read()
            if not ok:
                for missing_index in sorted(index for index in frame_specs if index >= frame_index):
                    annotations = frame_specs[missing_index]
                    for annotation in annotations:
                        counts[annotation["label"]]["false_negative"] += 1
                    if annotations:
                        missed_frames.append({"frame_index": missing_index,
                                              "missed_labels": [row["label"] for row in annotations],
                                              "reason": "frame_unreadable"})
                break
            decoded_frames += 1
            if frame_index in frame_specs:
                started = time.perf_counter()
                predictions = detector.detect(frame)
                inference_seconds += time.perf_counter() - started
                inference_calls += 1
                gt = frame_specs[frame_index]
                scored = score_frame(gt, list(predictions), iou_threshold)
                if include_per_frame:
                    per_frame.append({"frame_index": frame_index,
                                      "labelled_instances": len(gt),
                                      "predicted_instances": len(predictions)})
                for label, values in scored["counts"].items():
                    counts[label].update(values)
                confusion.update(scored["confusion"])
                if scored["missed_labels"]:
                    missed_frames.append({"frame_index": frame_index,
                                          "missed_labels": scored["missed_labels"]})
            frame_index += 1
    finally:
        capture.release()
    end_to_end_seconds = time.perf_counter() - end_to_end_started

    evaluation_date = datetime.now(timezone.utc).date().isoformat()
    per_label = {}
    qualified_results = {}
    reliability_notes = []
    for label in sorted(labels | set(counts)):
        tp = counts[label]["true_positive"]
        fp = counts[label]["false_positive"]
        fn = counts[label]["false_negative"]
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        support = tp + fn
        estimate_status = (
            "insufficient data for reliable estimate" if support < 100
            else "sample count threshold met; results remain specific to this dataset and method"
        )
        if support < 100:
            reliability_notes.append(f"{label}: insufficient data for reliable estimate ({support} labelled instances; minimum 100).")
        per_label[label] = {"true_positive": tp, "false_positive": fp, "false_negative": fn,
                            "labelled_instances": support,
                            "precision": precision, "recall": recall, "f1": f1,
                            "estimate_status": estimate_status}
        qualified_results[label] = (
            f"Precision {precision:.2f} on {support} labelled {label} instances in 1 recorded clip "
            f"from {manifest['site_context']}, labelled using {manifest['labeling_method']}, "
            f"evaluated {evaluation_date}."
        )

    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "evaluation_date_utc": evaluation_date,
        "dataset": {"name": manifest["dataset_name"], "permission": manifest["permission"],
                    "source_type": manifest["source_type"], "dataset_version": manifest["dataset_version"],
                    "dvc_hash": manifest["dvc_hash"].lower(),
                    "site_context": manifest["site_context"], "clip_count": 1,
                    "labels_reference": manifest["labels_reference"],
                    "purpose": manifest["purpose"], "retention_until": manifest["retention_until"],
                    "deletion_process": manifest["deletion_process"],
                    "storage_reference": manifest["storage_reference"],
                    "labeling_method": manifest["labeling_method"],
                    "labelled_frames": len(frame_specs), "decoded_frames": decoded_frames},
        "method": {"matching": "greedy one-to-one IoU per reviewed frame; class-aware scoring after match",
                   "iou_threshold": iou_threshold,
                   "detector_threshold": detector.conf,
                   "model_path": model_path or str(detector.model_path),
                   "dataset_dvc_hash": manifest["dvc_hash"].lower(),
                   "frame_sampling": "only manifest-listed reviewed frames; decoded in source order",
                   "limitations": ["Only frames listed in the manifest are scored.",
                                   "Unreviewed frames and incomplete labels can change these results.",
                                   "Results do not generalize to other sites, camera angles, lighting, or seasons.",
                                   "Review labels measure incident workflow quality separately.",
                                   "This offline report is internal-only and not a product accuracy claim."]},
        "detector": {"model": detector.model_path.name, "model_path": model_path or str(detector.model_path), "device": detector.device,
                     "imgsz": detector.imgsz, "label_taxonomy": "person/vehicle/other"},
        "per_label": per_label,
        "qualified_result_language": qualified_results,
        "reliability_notes": reliability_notes,
        "report_use": {"status": "internal_only", "external_approval_required": True},
        "next_steps": ["Evaluate additional labelled clips from multiple sites and camera conditions.",
                       "Increase reviewed instances to at least 100 for every reported label.",
                       "Record label disagreement and repeat the evaluation on permitted pilot footage."],
        "per_frame": per_frame if include_per_frame else None,
        "confusion_counts": {actual: {predicted: amount for (row_actual, predicted), amount in confusion.items()
                                       if row_actual == actual}
                             for actual in sorted({actual for actual, _ in confusion})},
        "missed_frames": missed_frames,
        "performance": {"inference_calls": inference_calls,
                        "inference_fps": inference_calls / inference_seconds if inference_seconds else 0.0,
                        "end_to_end_seconds": end_to_end_seconds},
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, help="Local Ultralytics .pt/.onnx/OpenVINO model path")
    parser.add_argument("--labels", required=True, type=Path, help="JSON labelled-frame manifest")
    parser.add_argument("--footage", "--video", dest="footage", required=True, type=Path,
                        help="Recorded video matching the labelled manifest")
    parser.add_argument("--iou", type=float, default=0.5, help="IoU match threshold (default: 0.5)")
    parser.add_argument("--conf", type=float, default=0.25, help="Detection threshold (default: 0.25)")
    parser.add_argument("--device", default="cpu", help="Ultralytics device, e.g. cpu or 0")
    parser.add_argument("--imgsz", type=int, default=640, help="Inference letterbox size")
    parser.add_argument("--output-dir", type=Path, default=Path("reports"))
    parser.add_argument("--per-frame", action="store_true",
                        help="Include detection counts for each reviewed frame")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not 0 < args.iou <= 1:
        raise SystemExit("--iou must be in (0, 1]")
    if not args.footage.is_file() or not args.labels.is_file():
        raise SystemExit("The video and labelled manifest must be local files")
    try:
        manifest = _load_manifest(args.labels)
        detector = YoloDetector(args.model, conf=args.conf, device=args.device, imgsz=args.imgsz)
        report = evaluate(args.footage, manifest, detector, args.iou,
                          include_per_frame=args.per_frame, model_path=args.model)
    except (ValueError, OSError, ImportError, json.JSONDecodeError) as exc:
        raise SystemExit(str(exc)) from exc
    args.output_dir.mkdir(parents=True, exist_ok=True)
    filename = "eval_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + ".json"
    report_path = args.output_dir / filename
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Wrote offline evaluation report: {report_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
