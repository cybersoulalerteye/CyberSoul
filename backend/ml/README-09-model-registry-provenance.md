# ML README 09 — Model Registry, Versioning & Provenance
# CyberSoul AlertEye — Machine Learning Module

## Registry

`ml/models/registry.json` is the tracked model metadata file. Model weights are
ignored by Git; only registry metadata is tracked. Registry
entries are added with the append-only CLI and cannot replace an existing ID or
reuse an existing model path.

```powershell
cd backend
python -m scripts.model_registry list
python -m scripts.model_registry register `
  --id yolov8n-coco-v1 `
  --path ml/models/yolov8n-coco-v1.onnx `
  --format onnx `
  --source "pretrained COCO" `
  --eval-report reports/eval_2026-12-03T120000Z.json
```

Registration records the model file's SHA-256 digest, source, format, creation
date, and local evaluation report reference. The report must include a DVC
dataset hash. A changed file needs a new versioned path and registry ID. The
worker verifies the file digest before loading it and fails the job if the
registered file has changed or disappeared.

The deterministic stub is registered as `stub-v1` and does not require an
evaluation report. `unknown-legacy-v1` identifies historical jobs whose model
cannot be established from stored data; it is not a quality or model claim.

## Processing provenance

- Each new `processing_jobs` row stores `model_id` when queued. Explicit retries
  keep the original model ID.
- Each detection points to its processing job, so its model ID is resolved by
  joining `detections.processing_job_id` to `processing_jobs.model_id`.
- Each new incident stores both `processing_job_id` and `model_id`. Incident
  detail returns these values directly, including a traceable route from the
  incident to the recorded asset, processing job, and registry entry.
- Existing incidents are linked to the latest completed job for their asset
  when possible. Records with no recoverable job use `unknown-legacy-v1`.

The API does not turn provenance into an accuracy, correctness, or
generalization claim. A model ID identifies the software and data path recorded
for processing only.

## Evaluation gate

Configured YOLO models must resolve to a registry entry with an unchanged file
digest and a completed offline evaluation report before evidence can be queued.
The stub is exempt. Evaluation reports and datasets remain local/private; the
registry stores only their reference and DVC content hash in the report.

See [ML README 08](../README-08-detector-evaluation.md) for evaluation method,
sample-size warnings, permissions, and report limits.
