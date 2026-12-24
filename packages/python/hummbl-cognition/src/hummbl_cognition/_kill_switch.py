"""Whether the kill switch allows background jobs to run."""

from __future__ import annotations

import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)


def is_kill_switch_engaged() -> bool:
    """True unless a signed kill switch state says that nothing is stopped.

    The state is read from HUMMBL_STATE_DIR or KILL_SWITCH_STATE_DIR. If neither is
    set, or the state is missing, damaged, unsigned or wrongly signed, the answer is
    True: a job that cannot read the switch must not run.
    """
    raw = os.environ.get("HUMMBL_STATE_DIR") or os.environ.get("KILL_SWITCH_STATE_DIR")
    if not raw:
        logger.warning(
            "Kill switch state is not configured; blocking. "
            "Set HUMMBL_STATE_DIR to the folder that holds kill_switch_state.json"
        )
        return True
    try:
        from hummbl_governance.kill_switch import KillSwitch

        return bool(KillSwitch.load_from_file(Path(raw), require_existing=True).engaged)
    except Exception as exc:
        logger.warning("Kill switch check failed; blocking: %s", exc)
        return True
