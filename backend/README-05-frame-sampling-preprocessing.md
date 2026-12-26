# ML README 05 — Frame Sampling & Preprocessing
# CyberSoul AlertEye — Machine Learning Module

## Purpose

Control computational cost and input consistency: how frames are extracted
from recorded video and prepared for the detector.

## Sampling strategy

- Default: 2 FPS, configurable with `FRAME_SAMPLE_FPS` (legacy fallback alias:
  `WORKER_SAMPLE_FPS`).
- Security events such as intrusion and loitering are seconds-scale. Sampling
  at 2 FPS supports persistence and cooldown rules while using about half the
  inference compute of 5 FPS.
- Per-rule sampling rates for finer-grained rules, such as fast movement, are
  **PLANNED** for MVP.

The worker samples decoded frames sequentially. The configured rate must be a
positive number.

## Preprocessing

Preprocessing belongs in the detector adapter, not the worker:

- Decode recorded video with OpenCV (`cv2.VideoCapture`).
- Resize to the model input (for example, 640×640) while preserving aspect
  ratio with letterbox padding.
- Normalize pixel values for the model. The YOLO adapter uses RGB float values
  in the `[0, 1]` range.
- Convert OpenCV BGR frames to RGB model input.
- Keep original frame dimensions so predicted boxes can be mapped back to
  original-frame coordinates.

The YOLO adapter accepts non-empty, three-channel, uint8 BGR frames and applies
its configured image size (`DETECTOR_IMGSZ`, default `640`).

## Frame timestamps

For each sampled frame, `frame_ts_s` is the source-video time in seconds:

```text
frame_ts_s = frame_index / source_fps
```

Store this timestamp with every detection. The rule engine uses it for
persistence and cooldown calculations. Do not use system time: recorded
footage may be old, and wall-clock time does not describe a frame's position in
the video.

## Guardrails

- Keep preprocessing in the adapter so the worker stays model-agnostic.
- Do not write extracted frames to disk. Evidence clips follow the evidence
  storage policy.
- Process frames sequentially; do not accumulate a full video in memory.

## Definition of done

- [ ] Sampling rate can be configured without code changes.
- [ ] Preprocessing is checked with a sample video for dimensions and color
  order.
- [ ] `frame_ts_s` is correct relative to the source FPS.
- [ ] Frames are not accumulated for the full video in memory.

The repository's focused checks are in
`tests/test_frame_sampling_preprocessing.py` and cover configurable sampling,
letterbox dimensions and color conversion, source-FPS timestamps, and
sequential processing without full-video accumulation.
