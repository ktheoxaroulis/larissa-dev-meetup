"""Service Host: a Lambda durable function, one execution per evening.

The presenter taps "Open the evening" in /admin: one ordering window opens at once
(auto_open) and covers the whole interactive part, orders, break and chaos round.
For each ordering window:
  callback  wait for the presenter to tap "Open orders" (skipped with auto_open)
  step      status OPEN, ends_at = now + window
  wait      the window minus 2 minutes   (sleeps, no compute billed)
  step      status LAST_CALL
  wait      2 minutes
  step      status BREAK (or FINISHED after the last window)

The API only accepts new orders while the status is OPEN or LAST_CALL.
"""

import os

from aws_durable_execution_sdk_python import (DurableContext, StepContext,
                                              durable_execution, durable_step)
from aws_durable_execution_sdk_python.config import Duration

from common import now_ms, update_item

WINDOW_MINUTES = int(os.environ.get("WINDOW_MINUTES", "15"))
LAST_CALL_SECONDS = 120


def sleep(context, seconds):
    """Durable wait: the function is suspended and nothing is billed."""
    context.wait(Duration.from_seconds(seconds))


def mine(run_id):
    """Only touch the service while it is still this execution's evening: the presenter
    may have closed it early ("Close the evening") and opened a new one."""
    return (dict(condition="run_id = :crun", values={":crun": run_id}) if run_id else {})


@durable_step
def set_service(ctx: StepContext, fields: dict, run_id: str = "") -> bool:
    return update_item("service", dict(fields, updated_at=now_ms()), **mine(run_id))


@durable_step
def open_window(ctx: StepContext, window: int, minutes: int, run_id: str = "") -> int:
    ends_at = now_ms() + minutes * 60 * 1000
    ok = update_item("service", {"status": "OPEN", "window": window, "ends_at": ends_at,
                                 "callback_id": None, "updated_at": now_ms()}, **mine(run_id))
    return ends_at if ok else 0


@durable_execution
def handler(event: dict, context: DurableContext) -> dict:
    windows = int(event.get("windows", 1))
    minutes = int(event.get("minutes", WINDOW_MINUTES))
    auto_open = bool(event.get("auto_open", True))
    run_id = str(event.get("run_id", ""))

    for i in range(windows):
        if not (auto_open and i == 0):
            go = context.create_callback(name=f"open-window-{i}")
            if not context.step(set_service({"status": "CLOSED" if i == 0 else "BREAK",
                                             "window": i, "callback_id": go.callback_id,
                                             "ends_at": None}, run_id)):
                return {"closed_early": True}
            go.result()  # the presenter taps "Open orders"

        if not context.step(open_window(i, minutes, run_id)):
            return {"closed_early": True}
        sleep(context, max(minutes * 60 - LAST_CALL_SECONDS, 30))
        if not context.step(set_service({"status": "LAST_CALL"}, run_id)):
            return {"closed_early": True}
        sleep(context, LAST_CALL_SECONDS)

    context.step(set_service({"status": "FINISHED", "callback_id": None, "ends_at": None,
                              "run_id": None}, run_id))
    return {"windows": windows}
