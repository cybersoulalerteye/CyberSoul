"""ML copy and review-boundary guardrail checks."""

import re
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
PROHIBITED_COPY = (
    r"\bAI\s+accuracy\b",
    r"\bdetection\s+rate\b",
    r"\bprecision\s+\d+(?:\.\d+)?%",
    r"\bpredicts\s+crime\b",
    r"\bprevents\s+incidents\b",
    r"\bguaranteed\s+detection\b",
    r"\bzero\s+false\s+alerts\b",
    r"\bperfect\s+detection\b",
    r"\bautonomous\s+security\s+decisions\b",
    r"\blive\s+CCTV\s+AI\b",
    r"\bre-identification\b",
    r"\bperson\s+identification\b",
)


def test_ml_directory_has_no_prohibited_product_copy() -> None:
    patterns = [re.compile(pattern, re.IGNORECASE) for pattern in PROHIBITED_COPY]
    text_suffixes = {".md", ".json", ".py", ".txt", ".yaml", ".yml"}
    files = [
        path for path in (BACKEND_ROOT / "ml").rglob("*")
        if path.is_file() and path.suffix.lower() in text_suffixes
    ]
    matches = [
        f"{path.relative_to(BACKEND_ROOT)}: {pattern.pattern}"
        for path in files
        for pattern in patterns
        if pattern.search(path.read_text(encoding="utf-8"))
    ]
    assert matches == []
