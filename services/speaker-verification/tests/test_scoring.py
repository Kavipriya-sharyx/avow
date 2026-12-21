import numpy as np
import pytest

from app import report, scoring


def test_eer_perfect_separation():
    eer, threshold = scoring.equal_error_rate([0.7, 0.8, 0.9], [0.1, 0.2, 0.3])
    assert eer == 0 and threshold == pytest.approx(0.5)


def test_eer_overlap():
    eer, threshold = scoring.equal_error_rate([0.3, 0.6, 0.7, 0.8], [0.1, 0.2, 0.4, 0.5])
    assert eer == pytest.approx(0.25) and 0.4 < threshold < 0.6


def test_eer_reversed_scores():
    eer, _ = scoring.equal_error_rate([0.1, 0.2], [0.8, 0.9])
    assert eer >= 0.5


def test_eer_needs_both_groups():
    assert scoring.equal_error_rate([], [0.1]) is None
    assert scoring.equal_error_rate([0.1], []) is None


def test_pairs():
    staff = {f"c{i}": f"staff_0{i % 4}" for i in range(20)}
    rng = np.random.default_rng(0)
    pairs = scoring.all_pairs(staff, {c: rng.normal(size=192) for c in staff})
    assert len(pairs) == 190
    assert sum(p["same_speaker"] for p in pairs) == 40


def test_report_with_one_speaker():
    pairs = scoring.all_pairs({"a": "staff_01", "b": "staff_01"}, {"a": np.ones(192), "b": np.ones(192)})
    result = report.build(pairs, [], [], 0.25)
    assert result["eer"] is None and result["warnings"]
    assert "EER: n/a" in report.markdown(result)
    assert report.histogram_png(result).startswith(b"\x89PNG")
