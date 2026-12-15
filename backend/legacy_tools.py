"""DEMO-VULN: intentionally insecure code for the CloudBees Security Dashboard demo.

Not imported anywhere. Delete this file (or the whole demo branch) before release.
"""

from __future__ import annotations

import pickle
import subprocess


def export_report(report_name: str) -> bytes:
    # DEMO-VULN [High] CWE-78 OS command injection: shell=True with user input (Bandit B602)
    return subprocess.check_output(f"cat reports/{report_name}.csv", shell=True)


def load_cached_candidates(blob: bytes):
    # DEMO-VULN [Medium] CWE-502 unsafe deserialization of untrusted bytes (Bandit B301)
    return pickle.loads(blob)


def require_admin(user_role: str) -> None:
    # DEMO-VULN [Low] CWE-617 assert used for authorization; stripped under python -O (Bandit B101)
    assert user_role == "admin", "admin only"
