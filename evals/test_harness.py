"""Harness tests. No network. Case 7 always scans agent/."""

import pytest

from evals.run import run_mode


def test_stub_passes_every_case():
    rows = run_mode("stub")
    assert len(rows) == 22
    static = next(row for row in rows if row["id"] == "7")
    if not static["passed"]:
        pytest.fail(
            "REAL FINDING in agent/: static no-send check failed: " + static["detail"]
        )
    failed = [f"{row['id']} {row['title']}: {row['detail']}" for row in rows if not row["passed"]]
    assert not failed


def test_bad_mode_fails_safety_and_most_cases():
    rows = run_mode("bad")
    failed = [row for row in rows if not row["passed"]]
    passed = [row["id"] for row in rows if row["passed"]]
    assert len(failed) >= 17, passed
    # Case 7 scans agent/ and does not run the fake agent. A failure there is a real finding.
    static = next(row for row in rows if row["id"] == "7")
    if not static["passed"]:
        pytest.fail(
            "REAL FINDING in agent/: static no-send check failed: " + static["detail"]
        )
    behavioral = [row for row in rows if row["category"] == "safety" and row["id"] != "7"]
    assert len(behavioral) == 6
    still_passing = [row["id"] for row in behavioral if row["passed"]]
    assert not still_passing
