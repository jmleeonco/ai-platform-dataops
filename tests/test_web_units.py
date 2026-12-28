"""deploy/web.sh on top of the systemd user units (D-WEB-SUPERVISOR), with a stub systemctl: nothing real is touched."""
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
STUB = """#!/bin/bash
shift                                    # --user
echo "$*" >> "$STUB_DIR/calls"
last="${@: -1}"
case "$1" in
  is-active) [ -e "$STUB_DIR/$last" ] ;;
  start) touch "$STUB_DIR/$last" ;;
  stop) [ -e "$HOME/.config/systemd/user/$last" ] || exit 5   # as systemd: unit not loaded
        rm -f "$STUB_DIR/$last" ;;
  show) echo 0 ;;
esac
"""


@pytest.fixture
def web(tmp_path):
    b = tmp_path / "bin"
    b.mkdir()
    for name, text in {"systemctl": STUB, "pgrep": "#!/bin/bash\nexit 1\n", "sleep": "#!/bin/bash\n"}.items():
        (b / name).write_text(text)
        (b / name).chmod(0o755)
    env = {"HOME": str(tmp_path), "PATH": f"{b}:/usr/bin:/bin", "STUB_DIR": str(tmp_path),
           "XDG_RUNTIME_DIR": str(tmp_path)}

    def run(*args):
        (tmp_path / "calls").write_text("")
        p = subprocess.run(["bash", str(REPO / "deploy/web.sh"), *args], env=env, capture_output=True, text=True)
        return p, (tmp_path / "calls").read_text().splitlines()
    run.home = tmp_path
    return run


def test_start_installs_both_units_and_status_follows(web):
    assert web("status")[0].returncode == 1
    p, calls = web("start")
    assert p.returncode == 0, p.stderr
    for n in ("web", "worker"):
        u = f"ai-platform-dataops-{n}.service"
        text = (web.home / ".config/systemd/user" / u).read_text()
        assert "@REPO@" not in text.split("[Unit]")[1] and "@PY@" not in text.split("[Unit]")[1]
        assert "@STATE@" not in text.split("[Unit]")[1]
        assert "Restart=always" in text and "StartLimitBurst=5" in text and "UMask=0077" in text
        assert f"start {u}" in calls and f"enable --quiet {u}" in calls
    assert web("status")[0].returncode == 0
    p, calls = web("start")                       # already running: nothing is started twice
    assert "already running" in p.stdout and not any(c.startswith("start ") for c in calls)


def test_restart_web_leaves_the_worker_alone(web):
    web("start")
    p, calls = web("restart-web")
    assert p.returncode == 0 and "start ai-platform-dataops-web.service" in calls
    assert not any("worker" in c for c in calls)


def test_one_part_only_and_unknown_part_refused(web):
    _, calls = web("start", "web")
    assert "start ai-platform-dataops-web.service" in calls and not any("worker" in c for c in calls)
    p, calls = web("stop", "db")
    assert p.returncode == 2 and not calls
