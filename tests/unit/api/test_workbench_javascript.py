"""State-machine checks use Node only; real browser interactions remain CUA drills."""

import shutil
import subprocess

import pytest

from tests.support.paths import ROOT


def test_pending_save_faults_and_reload():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for workbench JavaScript state-machine verification")
    subprocess.run(
        [node, "--test", "tests/helpers/pending-save.test.mjs"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        timeout=15,
    )
