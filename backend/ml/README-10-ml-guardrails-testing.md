# ML README 10 — ML Guardrails, Testing & What Not to Claim
# CyberSoul AlertEye — Machine Learning Module

## Purpose

Keep the boundary clear between detections from recorded frames, rule-based
incident candidates, and claims about detector quality. Humans review
candidates before an incident can be resolved.

## Testing strategy

- Unit tests check that Stub and YOLO adapters return the same detection shape.
- Unit tests cover label normalization, retaining person and vehicle labels and
  dropping unknown classes.
- Unit tests verify sampled timestamps are derived from the source video frame
  rate.
- Integration tests process a short clip with a stub detector and create
  incident candidates through the rule engine.
- Adapter tests run YOLO against frames from a short generated clip and check
  that structured detections are returned. They do not assert quality.
- The offline evaluation harness produces a report with dataset and method
  metadata. It is not a CI quality gate.
- Provenance tests verify that a processing job's `model_id` reaches its
  incident.
- Incident lifecycle tests verify that a review label is required before
  resolution.

## Copy guardrails

Do not make unqualified performance claims, promises about preventing crime or
detecting every event, or claims that the system makes security decisions on
its own. Do not describe recorded-video processing as live camera AI. Do not
describe ephemeral tracker IDs as identifying a person.

Performance figures belong only in internal evaluation reports with their
dataset, annotation method, model, thresholds, date, and limitations. Do not
present them as product quality claims. Review labels describe operator
judgments and are not ground truth.

Allowed descriptions include “candidate event,” “detection record,” “reviewed
label,” “stub baseline,” “pretrained detector,” “benchmark pending,” and
“human review required.”

## Internal description

The ML module produces object detections from recorded frames using a stub or
YOLO adapter. A rule engine turns detections into incident candidates, and
humans review them. Detection quality is measured offline and is not claimed in
the product until pilot validation.

## Human review boundary

Detection output can create an unreviewed incident candidate. The UI must keep
that state explicit and provide an operator review action. The backend refuses
to resolve an incident without an allowed review label, so detection output
alone cannot complete the incident lifecycle.

## Definition of done

- No prohibited product claim appears in the `ml/` documentation or metadata.
- Detector interface parity and label normalization are covered by unit tests.
- Stub processing is covered end-to-end through incident creation.
- YOLO adapter output is checked on frames read from a short clip, without a
  quality assertion.
- The evaluation harness writes method metadata with its report.
- `model_id` is verified from job through incident.
- Human review is required before resolution.
