"""Scoring semantics for the offline labelled-frame evaluation harness."""

from scripts.evaluate_detector import score_frame


def test_iou_match_tracks_true_positive_and_class_confusion_counts():
    ground_truth = [
        {"label": "person", "bbox": (0.1, 0.1, 0.5, 0.8)},
        {"label": "vehicle", "bbox": (0.6, 0.1, 0.9, 0.7)},
    ]
    predictions = [
        {"label": "person", "bbox": {"x1": 0.1, "y1": 0.1, "x2": 0.5, "y2": 0.8}},
        {"label": "person", "bbox": {"x1": 0.6, "y1": 0.1, "x2": 0.9, "y2": 0.7}},
    ]

    result = score_frame(ground_truth, predictions, iou_threshold=0.5)

    assert result["counts"]["person"]["true_positive"] == 1
    assert result["counts"]["person"]["false_positive"] == 1
    assert result["counts"]["vehicle"]["false_negative"] == 1
    assert result["confusion"][("vehicle", "person")] == 1
    assert result["missed_labels"] == ["vehicle"]


def test_unmatched_prediction_and_ground_truth_are_reported():
    result = score_frame(
        [{"label": "person", "bbox": (0, 0, 0.2, 0.2)}],
        [{"label": "vehicle", "bbox": {"x1": 0.7, "y1": 0.7, "x2": 0.9, "y2": 0.9}}],
        iou_threshold=0.5,
    )

    assert result["counts"]["person"]["false_negative"] == 1
    assert result["counts"]["vehicle"]["false_positive"] == 1
    assert result["missed_labels"] == ["person"]
