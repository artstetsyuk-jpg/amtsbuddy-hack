"""Offline demo runner: three personas, no network, real data/ left untouched."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


def _files(folder):
    if not folder.exists():
        return set()
    return {path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file()}


def test_offline_demo_people(tmp_path):
    before = _files(DATA)
    env = os.environ.copy()
    env["AMTSBUDDY_DEMO_ROOT"] = str(tmp_path / "demo_run")
    env.pop("XAI_API_KEY", None)
    outputs = {}
    for person in ("olena", "lukas", "priya"):
        proc = subprocess.run(
            [sys.executable, "-m", "demo.run", person],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
        )
        outputs[person] = proc
        assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr

    olena = outputs["olena"].stdout
    assert "suspected_scam" in olena
    red = olena.find("Pre-flight: red")
    green = olena.find("Pre-flight: green")
    assert 0 <= red < green
    assert "1820.96" in olena
    olena_out = tmp_path / "demo_run" / "olena" / "output"
    assert list(olena_out.glob("*.pdf"))
    assert list(olena_out.glob("*.ics"))

    lukas = outputs["lukas"].stdout
    assert "suspected_scam" in lukas
    assert "Anmeldebescheinigung" in lukas or "EU registration" in lukas
    assert list((tmp_path / "demo_run" / "lukas" / "output").glob("*.ics"))

    priya = outputs["priya"].stdout
    assert "Meldezettel" in priya
    assert "today" in priya
    assert list((tmp_path / "demo_run" / "priya" / "output").glob("*.ics"))

    assert _files(DATA) == before
