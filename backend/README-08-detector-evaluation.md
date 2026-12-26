# README 08 — YOLO Detector Adapter & Evaluation Harness
# CyberSoul AlertEye Backend

## Detector adapter

`app.detection.adapters.YoloDetector` implements the worker's detector
interface. It loads a local Ultralytics model path from `DETECTOR_MODEL_PATH`
and accepts `.pt`, `.onnx`, or an OpenVINO export directory when the matching
runtime is installed. The path must already exist; the adapter does not fetch
weights or use a hardcoded model.

Configure inference with `DETECTOR_CONF` (default `0.25`), `DETECTOR_DEVICE`
(default `cpu`), and `DETECTOR_IMGSZ` (default `640`). Initialization warms up
the model once. Inputs must be non-empty, three-channel, uint8 BGR frames.
`DETECTOR_CONFIDENCE` is also accepted as the confidence-threshold alias.
`FRAME_SAMPLE_FPS` (default `2`, with `WORKER_SAMPLE_FPS` as fallback alias)
configures the worker's frame-sampling rate. `TRACKER_BACKEND=none` uses the
IoU/time fallback; `bytetrack` enables the optional ByteTrack adapter.
`preprocess_yolo_frame` / `YoloDetector.preprocess` performs aspect-ratio-preserving
letterbox resizing to `imgsz`, BGR→RGB conversion, `[0, 1]` normalization, and
returns original frame dimensions for bbox denormalisation; output boxes are
normalized against the original input dimensions. Exported static models can have fixed
input sizes, so validate their configuration on the target runtime.

YOLO output retains only `person` and common vehicle categories (`bicycle`,
`car`, `motorcycle`, `bus`, `truck`, and related transport classes). All other
and unknown classes are dropped and counted in worker logs. The shared label
normalizer also supports `other` for fixtures and evaluation annotations, but
the YOLO adapter does not emit that category. Confidence remains detection
context and is never used to calculate incident priority. The restricted-zone
rule still requires human review downstream.

Ultralytics supports exporting local weights, for example:

```python
from ultralytics import YOLO

model = YOLO("path/to/local-weights.pt")
model.export(format="onnx")
model.export(format="openvino")
```

Install the matching ONNX Runtime or OpenVINO runtime for the chosen export and
target machine. Record model version, export settings, device, image size, and
confidence threshold when comparing deployments. The offline evaluation report
records inference FPS. An adapter that loads a model does not establish
production performance.

## Offline labelled-video evaluation

The harness is an offline developer tool, not an API or product metric:

```powershell
cd backend
python -m pip install -r requirements-vision.txt
python -m scripts.evaluate_detector --model ml/models/yolov8n.onnx `
  --labels datasets/eval_001/labels.json `
  --footage datasets/eval_001/video.mp4 --iou 0.5 --conf 0.25
```

The JSON manifest must document source type, permission basis, purpose, retention
deadline, deletion process, private storage reference, DVC dataset version and
content hash, site context, label reference, labeling method, and reviewed frame
annotations. A Git commit alone does not satisfy the DVC hash requirement.
Customer footage also requires the signed permission record
reference, site owner, integrator, signature date, and `training_consent: false`.
Use `ml/permission-template.md` and `ml/dataset-manifest.example.json`. Boxes
use normalized `x1`, `y1`, `x2`, `y2`:

```json
{
  "dataset_name": "Synthetic sample, review set A",
  "source_type": "synthetic",
  "permission": "Synthetic fixture; no customer footage",
  "purpose": "Offline detector evaluation",
  "retention_until": "2030-01-01",
  "deletion_process": "Remove local evaluation copy by deadline",
  "storage_reference": "Private local evaluation storage",
  "dataset_version": "dvc:<dataset-revision>",
  "dvc_hash": "<replace-with-32-character-DVC-md5-hash>",
  "site_context": "Site A (or synthetic sample context)",
  "labels_reference": "labels.json in dataset version",
  "labeling_method": "Two reviewers on 10% sample; disagreements adjudicated",
  "frames": [
    {"frame_index": 0, "annotations": [{"label": "person", "bbox": {"x1": 0.2, "y1": 0.1, "x2": 0.4, "y2": 0.9}}]},
    {"frame_index": 30, "annotations": []}
  ]
}
```

An empty annotation list means that frame was reviewed and has no target objects.
Frames absent from the manifest are not scored. The harness decodes the full
recorded clip, runs inference only on annotated frames, and matches boxes
one-to-one at the requested IoU threshold. A matched box with the wrong class
counts as a false negative for its labelled class and a false positive for the
predicted class.

The manifest requires the dataset's DVC content hash. The report includes that
hash, dataset version, label reference, permission and retention metadata,
model path, confidence and IoU thresholds, frame sampling method, date,
per-label precision/recall/F1 and TP/FP/FN counts, confusion counts, missed
frames, and limitations. `--per-frame` adds counts for each reviewed frame.
Every label with fewer than 100 ground-truth instances is marked
"insufficient data for reliable estimate". Qualified result wording includes
the dataset/site context, instance count, clip count, labeling method, and
evaluation date. It writes to `backend/reports/eval_<UTC-date>.json`; reports
are git-ignored and are not exposed by the application. Reports are marked
internal-only and require Founder approval before external use. These results
do not generalize to other sites, camera angles, lighting, or seasons and do
not measure incident workflow quality.

No customer footage or model weights are included in this repository. Keep
actual footage and signed permission records in private access-controlled
storage. Customer footage is evaluation-only; training requires separate
explicit consent. Labels contain object classes and boxes only (no face
recognition or PII extraction). The manifest and labels must share the same
dataset version. Use a DVC-tracked private remote and keep its access controls
private. This prototype
does not itself obtain signatures, enforce remote storage ACLs, or delete files
on the retention date, so the named owner must complete and record those steps.
Run the harness only on recorded footage with documented permission. This does not
establish RTSP/ONVIF support or live inference.

## Tests

The detector tests check label normalization, adapter/stub output parity,
warm-up and inference arguments, input validation, and IoU evaluation scoring:

```powershell
cd backend
pytest tests/test_detector.py tests/test_detector_evaluation.py
```
