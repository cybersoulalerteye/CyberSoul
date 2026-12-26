# README 07 — Detection Worker & Job Processing
# CyberSoul AlertEye Backend

## Run the worker

Install the recorded-video dependencies from `requirements-vision.txt`, set the
same `DATABASE_URL`, `MEDIA_ROOT`, and `SECRET_KEY` as the API, then run:

```powershell
python -m app.workers
```

The worker polls queued jobs, starting with one worker by default. Set
`WORKER_CONCURRENCY` to increase the number of polling threads. A database row
lock plus a conditional status update claims a job once. Claiming increments
`attempts`, records `started_at`, moves the asset to Processing, and updates the
worker heartbeat. Each queued job also pins a registry `model_id`; retries use
that same version. See [ML README 09](ml/README-09-model-registry-provenance.md).

## Processing pipeline

The worker opens each asset through the private evidence storage adapter and
copies it into a short-lived private temporary file for OpenCV (`cv2.VideoCapture`).
Frames are decoded sequentially without accumulating all frames in memory and
without writing extracted frames to disk. Frames are sampled at `FRAME_SAMPLE_FPS`
(default `2`; legacy alias `WORKER_SAMPLE_FPS`) because security events
(intrusion, loitering) are seconds-scale and 2 FPS suffices for persistence and
cooldown rules while halving compute versus 5 FPS. Per-rule configurable sample
rates for finer granularity (such as fast movement) are documented as **PLANNED**
for MVP. Each sampled frame records `frame_ts_s = frame_index / source_fps`
(never wall-clock time) so rule persistence works accurately on older recorded
footage. Preprocessing (aspect-ratio-preserving letterbox, BGR→RGB conversion,
pixel normalization, and original frame dimensions for bbox denormalisation)
lives in the detector adapter so the worker stays model-agnostic.
`DETECTOR_BACKEND=stub` performs
deterministic fixture lookup; without a matching fixture event it returns no
detections. Set `DETECTOR_FIXTURE_PATH` to a JSON array containing `frame_ts_s`,
normalized `bbox`, stable `label`, `confidence`, and optional `tracker_id`
values. Fixture values are synthetic test inputs, not performance evidence.
Matching tracker IDs are linearly interpolated between neighboring fixture
timestamps. `DETECTOR_BACKEND=yolo` loads `DETECTOR_MODEL_PATH` using
the optional Ultralytics dependency. `TRACKER_BACKEND=bytetrack` enables
ByteTrack through the optional `trackers` and `supervision` dependencies.
`TRACKER_BACKEND=none` uses the deterministic IoU/time tracker as a less stable
fallback. Track IDs are scoped to one video asset and are not identity or
re-identification claims. Detections not yet assigned a ByteTrack ID remain
untracked for downstream fallback handling. Detections are batch inserted with
raw detector confidence as context only; confidence never contributes to
incident priority.

The job becomes Completed after detections are persisted. The worker then
calls `RuleEvaluationService` on the completed asset. Qualifying rule
candidates create audited incidents linked to recorded evidence. Rule
evaluation errors leave the processing job Completed with a
`rule_evaluation_failed` warning so already saved detections are not lost.

Progress is committed periodically, up to 95%, and set to 100% on completion.
`GET /api/jobs/:id` and the evidence detail endpoint expose status, progress,
attempts, sanitized error code, and warnings. No stack traces or local storage
paths are returned. Worker heartbeat rows record last-seen time and active job.

## Retry and failures

Failures use stable codes such as `unreadable_video`, `detector_unavailable`,
`detector_error`, and `processing_error`. Jobs automatically return to Queued
until `WORKER_MAX_ATTEMPTS` (default 3) is reached, then stay Failed. A
site-authorized operator, manager, or admin can explicitly retry a Failed job
with `POST /api/jobs/:id/retry`; that action is audited and creates a new job
row for the same asset with the same `model_id`. Job responses and evidence
metadata expose the pinned model version. The failed job and its attempts remain in history.
Automatic worker retries continue on the same job row and increment its
`attempts`. Reprocessing clears earlier detections for that job before adding
new ones.

If decoding ends after valid frames, the job completes with a warning. A video
that cannot produce a readable first frame fails without creating incidents.
All processing concerns recorded evidence only; job success is not an accuracy
claim and does not imply live camera support.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `FRAME_SAMPLE_FPS` | `2` | Upper sampling rate for decoded video frames (`WORKER_SAMPLE_FPS` fallback alias) |
| `WORKER_CONCURRENCY` | `1` | Number of independent polling worker threads |
| `WORKER_MAX_ATTEMPTS` | `3` | Automatic claims before terminal failure |
| `WORKER_POLL_SECONDS` | `2` | Idle poll interval |
| `WORKER_PROGRESS_EVERY` | `10` | Sampled frames between progress commits |
