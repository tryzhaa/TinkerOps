"""Poll for jobs, do them, report back. Run with `python -m helper.main`."""

import logging
import os
import sys
import time
from collections.abc import Callable
from typing import Any

from helper.client import HelperClient
from helper.render import render

log = logging.getLogger("helper")
HEARTBEAT_EVERY = 30  # seconds; the server calls the helper offline after four missed beats
POLL_EVERY = 5

Handler = Callable[[dict[str, Any]], bytes]


def _render_job(payload: dict[str, Any]) -> bytes:
    return render(payload["html"], payload.get("format", "pdf"), payload.get("size"))


HANDLERS: dict[str, Handler] = {"render_letter": _render_job, "render_poster": _render_job}


def work_once(client: HelperClient, handlers: dict[str, Handler] | None = None) -> bool:
    """Claim and do one job. Returns whether there was one."""
    job = client.claim()
    if job is None:
        return False
    handler = (handlers or HANDLERS).get(job["kind"])
    try:
        if handler is None:
            raise ValueError("unsupported job kind")
        data = handler(job["payload"])
    except Exception as error:
        # Only the class of error is sent: the message could hold page contents.
        log.warning("job %s failed: %s", job["id"], type(error).__name__)
        client.fail(job["id"], type(error).__name__)
    else:
        client.submit(job["id"], data)
    return True


def run(
    client: HelperClient, sleep: Callable[[float], None] = time.sleep, forever: bool = True
) -> None:
    last_beat = 0.0
    while True:
        if time.monotonic() - last_beat >= HEARTBEAT_EVERY:
            client.heartbeat()
            last_beat = time.monotonic()
        if not work_once(client):
            sleep(POLL_EVERY)
        if not forever:
            return


def main() -> int:
    url, token = os.environ.get("TINKEROPS_URL"), os.environ.get("HELPER_TOKEN")
    if not url or not token:
        print("Set TINKEROPS_URL and HELPER_TOKEN first.", file=sys.stderr)
        return 2
    logging.basicConfig(level=logging.INFO)
    run(HelperClient(url, token))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
