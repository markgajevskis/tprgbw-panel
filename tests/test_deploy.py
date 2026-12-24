"""pi/deploy.sh, with a folder that plays the Pi."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent

# Runs the command here instead, inside the folder.
SSH = """#!/bin/sh
for command; do :; done
exec sh -c "$(echo "$command" | sed "s#/local_apps#$PI/local_apps#g; s#bash -l#bash#")"
"""
HA = """#!/bin/sh
echo "$*" >> "$PI/calls"
case "$*" in
  "apps info"*) cat "$PI/info" 2>/dev/null || echo '{"data": {}}' ;;
  *"$BROKEN"*) echo "Processing..."; echo "Error: no space left"; exit 1 ;;
  "store apps install"*) echo '{"data": {"version": "1.0", "state": "started"}}' > "$PI/info" ;;
esac
"""


@pytest.fixture
def deploy(tmp_path):
    tools = tmp_path / "bin"
    (tmp_path / "local_apps").mkdir()
    tools.mkdir()
    for name, text in {"ssh": SSH, "ha": HA, "sleep": "#!/bin/sh\n"}.items():
        (tools / name).write_text(text)
        (tools / name).chmod(0o755)

    def run(broken="nothing"):
        environment = os.environ | {"PATH": f"{tools}:{os.environ['PATH']}", "PI": str(tmp_path), "BROKEN": broken}
        # The address can't exist, so a test never reaches a real Pi.
        return subprocess.run([ROOT / "pi/deploy.sh", "root@pi.invalid"], env=environment, capture_output=True, text=True,
                              timeout=20)
    return run


def test_it_copies_the_app_and_installs_it(deploy, tmp_path):
    result = deploy()
    assert result.returncode == 0 and "local_tprgbw_panel 1.0: started" in result.stdout
    assert "store apps install local_tprgbw_panel" in (tmp_path / "calls").read_text()
    app = tmp_path / "local_apps/tprgbw_panel"
    assert (app / "panel/app.py").read_bytes() == (ROOT / "tprgbw_panel/panel/app.py").read_bytes()
    assert not list(app.rglob("__pycache__"))


def test_the_pi_builds_this_app_instead_of_downloading_the_published_one(deploy, tmp_path):
    deploy()
    assert "\nimage:" not in (tmp_path / "local_apps/tprgbw_panel/config.yaml").read_text()


@pytest.mark.parametrize("step", ["store reload", "store apps install"])
def test_a_failure_is_a_failure(deploy, step):
    result = deploy(broken=step)
    assert result.returncode != 0 and "no space left" in result.stdout
