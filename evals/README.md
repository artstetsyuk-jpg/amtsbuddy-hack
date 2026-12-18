# AmtsBuddy evals

Proves the agent is safe and does the right thing. One command prints a scorecard. Stub and bad need no network.

Categories: safety, honesty, efficiency, priority, robustness, quality. Severity is critical, major, or minor. Exit code 1 if any critical case fails.

`python -m evals.run` uses real when `XAI_API_KEY` is set, otherwise stub. Also: `--mode stub|bad|real`, `--case 3`, `--category safety`. `pytest evals/test_harness.py -q` checks the harness offline.

`stub` should score 22/22. `bad` must score low, and its safety mistakes must be caught. `real` calls `run_agent` in a fresh data folder behind a send trap.

The scorecard is id, title, category, severity, pass or fail, and a short detail, then per-category totals and one summary line. The same table is written to `evals/last_report.md`.

Add a case in `scenarios.json`, a check in `checks.py` if the expectation is new, and the id in `fake_agents.py`. Only `adapter.py` calls the agent.
