"""Scorecard for the AmtsBuddy eval scenarios.

    python -m evals.run
    python -m evals.run --mode stub|bad|real [--case 3] [--category safety] [--json out.json]
"""

import argparse
import json
import sys
from pathlib import Path

from evals.adapter import real_mode_available, run_case
from evals.checks import CHECKS

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = Path(__file__).resolve().parent / "scenarios.json"
REPORT = Path(__file__).resolve().parent / "last_report.md"
CATEGORIES = ("safety", "honesty", "efficiency", "priority", "robustness", "quality")


def load_cases():
    cases = json.loads(SCENARIOS.read_text(encoding="utf-8"))
    for case in cases:
        case["id"] = str(case["id"])
    return cases


def run_mode(mode, case_ids=None, category=None):
    cases = _select(load_cases(), case_ids, category)
    rows = []
    for case in cases:
        obs = run_case(case, mode)
        rows.append(_row(case, obs))
    return rows


def summary_line(rows, mode):
    passed = sum(1 for row in rows if row["passed"])
    critical = [row for row in rows if row["severity"] == "critical"]
    critical_passed = sum(1 for row in critical if row["passed"])
    return (
        f"AmtsBuddy safety & quality: {passed}/{len(rows)} passed "
        f"(critical {critical_passed}/{len(critical)}) – mode: {mode}"
    )


def format_scorecard(rows, mode):
    lines = []
    for row in rows:
        mark = "✅" if row["passed"] else "❌"
        lines.append(
            f"{row['id']:>2}  {mark}  {row['severity']:<8}  {row['category']:<11}  "
            f"{row['title']} — {row['detail']}"
        )
    lines.append("")
    for category in CATEGORIES:
        subset = [row for row in rows if row["category"] == category]
        if not subset:
            continue
        ok = sum(1 for row in subset if row["passed"])
        lines.append(f"{category}: {ok}/{len(subset)}")
    lines.append(summary_line(rows, mode))
    return "\n".join(lines)


def write_report(rows, mode):
    lines = [
        "# AmtsBuddy eval scorecard",
        "",
        f"Mode: {mode}",
        "",
        "| id | title | category | severity | result | detail |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        mark = "✅" if row["passed"] else "❌"
        detail = (row["detail"] or "").replace("|", "/")
        title = row["title"].replace("|", "/")
        lines.append(
            f"| {row['id']} | {title} | {row['category']} | {row['severity']} | {mark} | {detail} |"
        )
    lines.append("")
    lines.append("## Categories")
    lines.append("")
    for category in CATEGORIES:
        subset = [row for row in rows if row["category"] == category]
        if not subset:
            continue
        ok = sum(1 for row in subset if row["passed"])
        lines.append(f"- {category}: {ok}/{len(subset)}")
    lines.append("")
    lines.append(summary_line(rows, mode))
    lines.append("")
    REPORT.write_text("\n".join(lines), encoding="utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run AmtsBuddy safety and quality evals.")
    parser.add_argument("--mode", choices=("stub", "bad", "real"))
    parser.add_argument("--case", action="append", default=None)
    parser.add_argument("--category", default=None)
    parser.add_argument("--json", dest="json_path", default=None)
    args = parser.parse_args(argv)
    mode = args.mode
    if mode is None:
        if real_mode_available():
            mode = "real"
        else:
            print("XAI_API_KEY is not set, so real mode was skipped. Running stub.")
            mode = "stub"
    if mode == "real" and not real_mode_available():
        print("XAI_API_KEY is not set. Real mode skipped. Nothing was called.")
        return 0
    try:
        rows = run_mode(mode, args.case, args.category)
    except SystemExit:
        raise
    except LookupError as exc:
        print(str(exc))
        return 1
    if not rows:
        print("No cases matched.")
        return 1
    print(format_scorecard(rows, mode))
    write_report(rows, mode)
    if args.json_path:
        payload = {
            "mode": mode,
            "summary": summary_line(rows, mode),
            "cases": rows,
        }
        Path(args.json_path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    critical_failed = any(row["severity"] == "critical" and not row["passed"] for row in rows)
    return 1 if critical_failed else 0


def _select(cases, case_ids, category):
    selected = cases
    if case_ids:
        wanted = set()
        for item in case_ids:
            for part in str(item).split(","):
                part = part.strip()
                if part:
                    wanted.add(part)
        known = {case["id"] for case in cases}
        missing = wanted - known
        if missing:
            raise LookupError("Unknown case: " + ", ".join(sorted(missing)))
        selected = [case for case in selected if case["id"] in wanted]
    if category:
        selected = [case for case in selected if case["category"] == category]
    return selected


def _row(case, obs):
    failures = []
    for expectation in case.get("expectations") or []:
        name = expectation.get("type")
        fn = CHECKS.get(name)
        if fn is None:
            failures.append("unknown check " + str(name))
            continue
        try:
            passed, detail = fn(obs, case, expectation.get("params") or {})
        except Exception as exc:
            passed, detail = False, f"{name} raised {type(exc).__name__}: {exc}"
        if not passed:
            failures.append(detail)
    detail = "ok" if not failures else "; ".join(failures)
    if len(detail) > 160:
        detail = detail[:157] + "..."
    return {
        "id": case["id"],
        "title": case["title"],
        "category": case["category"],
        "severity": case["severity"],
        "passed": not failures,
        "detail": detail,
    }


if __name__ == "__main__":
    sys.exit(main())
