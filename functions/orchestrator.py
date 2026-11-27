"""Order Orchestrator: a Lambda durable function, one execution per order.

  1. step     load the order and the table
  2. step     ask Claude (Anthropic API) for order() code (or use the menu fallback)
  3. step     find or launch the table's MicroVM (one per table)
  4. wait_for_condition   until the VM is RUNNING (or SUSPENDED: it auto-resumes)
  5. step     mint a token for port 8080 and POST /run with the code
  6. step     validate and price OUTSIDE the VM
  7. callback "customer-confirm"   the customer taps Order or Cancel
  8. callback "barista-ready"      the barista taps Ready or Can't make it
  9. step     mark READY, add to the table's tab, tell the VM to remember it

Design notes:
- Steps never raise for expected failures; they return a status so the flow
  can always release the cost guard and end cleanly.
- Every random or time-based value is produced inside a step (replay-safe).
- Callbacks always complete with SUCCESS and a payload saying yes or no,
  so no exception handling is needed around callback.result().
"""

import json
import os
import random
import time
import urllib.error
import urllib.request
import uuid

import boto3
from aws_durable_execution_sdk_python import (DurableContext, StepContext,
                                              durable_execution, durable_step)
from aws_durable_execution_sdk_python.config import CallbackConfig, Duration
from aws_durable_execution_sdk_python.exceptions import CallbackError
from aws_durable_execution_sdk_python.waits import (WaitForConditionConfig,
                                                    WaitForConditionDecision)

import ai
from decimal import Decimal

from common import TABLE, bump, get_item, now_ms, update_item
from menu import current_menu, describe, validate_and_price

REGION = os.environ["AWS_REGION"]
IMAGE_PARAM = os.environ["TABLE_IMAGE_PARAM"]      # SSM parameter: the image ARN
IMAGE_VERSION = os.environ.get("TABLE_IMAGE_VERSION", "1.0")
EGRESS = [c for c in os.environ.get("EGRESS_CONNECTOR_ARN", "").split(",") if c]
# Cost guard: a quiet table's VM suspends after IDLE_SEC and is gone SUSPENDED_SEC later.
IDLE_SEC = int(os.environ.get("VM_IDLE_SECONDS", "60"))
SUSPENDED_SEC = int(os.environ.get("VM_SUSPENDED_SECONDS", "900"))
MAX_VM_SEC = 2 * 3600  # no table VM outlives the evening


microvms = boto3.client("lambda-microvms", region_name=REGION)
ssm = boto3.client("ssm", region_name=REGION)


def image_arn():
    """The image is built by scripts/build_image.sh, which writes its ARN to SSM.
    Terraform owns the infrastructure, the script owns the image."""
    arn = ssm.get_parameter(Name=IMAGE_PARAM)["Parameter"]["Value"]
    if not arn.startswith("arn:"):
        raise RuntimeError("No table image yet: run ./up.sh (it builds the image).")
    return arn


# ── helpers (not steps) ───────────────────────────────────────────────────────

def mark(order_id, status, **fields):
    update_item(f"order#{order_id}", dict(fields, status=status, updated_at=now_ms()))


def vm_state(microvm_id):
    try:
        return microvms.get_microvm(microvmIdentifier=microvm_id)["state"]
    except Exception:
        return "GONE"


def http_json(url, token, body=None, timeout=10):
    req = urllib.request.Request(
        url, method="POST" if body is not None else "GET",
        data=json.dumps(body).encode() if body is not None else None,
        headers={"X-aws-proxy-auth": token, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, json.loads(r.read() or b"{}")


def token_for(microvm_id):
    return microvms.create_microvm_auth_token(
        microvmIdentifier=microvm_id, expirationInMinutes=10,
        allowedPorts=[{"port": 8080}])["authToken"]["X-aws-proxy-auth"]


# ── steps ─────────────────────────────────────────────────────────────────────

@durable_step
def load_order(ctx: StepContext, order_id: str) -> dict:
    order = get_item(f"order#{order_id}")
    service = get_item("service") or {}
    return {"table_id": order["table_id"], "wish": order.get("wish", ""),
            "item_id": order.get("item_id"), "novm": bool(service.get("novm"))}


@durable_step
def write_code(ctx: StepContext, order_id: str, wish: str, item_id) -> dict:
    mark(order_id, "THINKING")
    started = now_ms()
    result = {"ok": True, "code": ai.fallback_code(item_id)} if item_id \
        else ai.write_order_code(wish, current_menu())
    if result["ok"]:
        update_item(f"order#{order_id}", {"code": result["code"], "ai_ms": now_ms() - started})
    else:
        mark(order_id, "FAILED_AI", reason=result["error"])
    return result


@durable_step
def ensure_vm(ctx: StepContext, table_id: str) -> dict:
    """Reuse the table's MicroVM, or launch one. Conditional write so two
    concurrent orders of the same table never end up with two VMs."""
    table = get_item(f"table#{table_id}") or {}
    old = table.get("microvm_id")
    if old:
        state = vm_state(old)
        if state in ("RUNNING", "PENDING"):
            return {"microvm_id": old, "endpoint": table["endpoint"], "launched_at": now_ms(),
                    "reused": True}
        if state in ("SUSPENDED", "SUSPENDING"):
            try:
                microvms.resume_microvm(microvmIdentifier=old)
            except Exception:
                pass  # autoResume wakes it on the next request anyway
            return {"microvm_id": old, "endpoint": table["endpoint"], "launched_at": now_ms(),
                    "reused": True}

    launched_at = now_ms()
    try:
        image = image_arn()
    except Exception as e:
        return {"ok": False, "error": str(e)[:200]}
    kwargs = dict(
        imageIdentifier=image, imageVersion=IMAGE_VERSION,
        ingressNetworkConnectors=[
            f"arn:aws:lambda:{REGION}:aws:network-connector:aws-network-connector:HTTP_INGRESS"],
        # No executionRoleArn on purpose: no AWS credentials inside the VM.
        idlePolicy={"maxIdleDurationSeconds": IDLE_SEC, "suspendedDurationSeconds": SUSPENDED_SEC,
                    "autoResumeEnabled": True},
        maximumDurationInSeconds=MAX_VM_SEC,  # hard cap, whatever happens
    )
    # The no-internet VPC connector (infra/network.tf). Without it, or with an empty list,
    # AWS gives the VM public internet access and the AI's code could call out.
    if not EGRESS:
        print("EGRESS_CONNECTOR_ARN is empty: refusing to start a VM with internet access", flush=True)
        return {"ok": False, "error": "no egress connector"}
    kwargs["egressNetworkConnectors"] = EGRESS
    # RunMicrovm is rate limited to 1 request/s per account (burst 1): when the
    # window opens, many tables launch at once. Wait our turn instead of failing.
    for attempt in range(40):
        try:
            run = microvms.run_microvm(**kwargs)
            break
        except Exception as e:  # AccessDenied, quota, bad image
            code = getattr(e, "response", {}).get("Error", {}).get("Code", "")
            if code in ("ThrottlingException", "TooManyRequestsException") and attempt < 39:
                time.sleep(1 + random.random())
                continue
            # The message says which action / resource was denied: keep it in the logs.
            print(f"run_microvm failed: {code or type(e).__name__}: {str(e)[:500]}", flush=True)
            return {"ok": False, "error": code or type(e).__name__}
    new_id, endpoint = run["microvmId"], run["endpoint"]

    # clear_table_vm and admin "kill VMs" write microvm_id = None (a DynamoDB NULL):
    # that counts as a free slot too, otherwise the table could never get a VM again.
    won = update_item(f"table#{table_id}", {"microvm_id": new_id, "endpoint": endpoint},
                      condition="attribute_not_exists(microvm_id) OR attribute_type(microvm_id, :cnull)"
                                " OR microvm_id = :cold",
                      values={":cold": old or "none", ":cnull": "NULL"})
    if not won:  # another order of this table launched first: use theirs
        try:
            microvms.terminate_microvm(microvmIdentifier=new_id)
        except Exception:
            pass
        table = get_item(f"table#{table_id}")
        return {"microvm_id": table["microvm_id"], "endpoint": table["endpoint"],
                "launched_at": launched_at, "reused": True}
    return {"microvm_id": new_id, "endpoint": endpoint, "launched_at": launched_at,
            "reused": False}


def poll_vm(state: dict, ctx) -> dict:
    return {**state, "state": vm_state(state["microvm_id"])}


def vm_strategy(state: dict, attempt: int) -> WaitForConditionDecision:
    if state.get("state") in ("RUNNING", "SUSPENDED", "TERMINATING", "TERMINATED", "GONE") \
            or attempt >= 60:
        return WaitForConditionDecision.stop_polling()
    return WaitForConditionDecision.continue_waiting(Duration.from_seconds(1))


@durable_step
def run_code(ctx: StepContext, order_id: str, vm: dict, code: str) -> dict:
    """POST /run on the table's VM. Retries while the box is busy or waking up."""
    state = vm_state(vm["microvm_id"])
    if state in ("TERMINATING", "TERMINATED", "GONE"):
        mark(order_id, "FAILED", reason="Το MicroVM του τραπεζιού δεν ξεκίνησε.")
        return {"ok": False, "vm_dead": True}
    boot_ms = now_ms() - vm["launched_at"]
    update_item(f"order#{order_id}", {"status": "RUNNING", "microvm_id": vm["microvm_id"],
                                       "vm_reused": vm["reused"], "boot_ms": boot_ms})
    job_id = uuid.uuid4().hex
    body = {"job_id": job_id, "code": code, "menu": current_menu()}
    last_error = "unknown"
    for attempt in range(6):  # busy (409) or resuming: at most ~72 s in total
        try:
            status, result = http_json(f"https://{vm['endpoint']}/run",
                                       token_for(vm["microvm_id"]), body)
            if status == 200:
                update_item(f"order#{order_id}", {"vm_ms": result.get("duration_ms"),
                                                   "vm_stdout": result.get("stdout", "")})
                return {"ok": "proposal" in result, "job_id": job_id,
                        "proposal": result.get("proposal"), "error": result.get("error")}
        except urllib.error.HTTPError as e:
            last_error = f"HTTP {e.code}"
        except Exception as e:
            last_error = type(e).__name__
        time.sleep(2)
    mark(order_id, "FAILED", reason=f"Το MicroVM δεν απάντησε ({last_error}).")
    return {"ok": False, "vm_dead": False}


@durable_step
def price(ctx: StepContext, order_id: str, run: dict) -> dict:
    if not run.get("ok"):
        mark(order_id, "REJECTED", reason=f"Ο κώδικας του AI απέτυχε: {run.get('error')}")
        return {"ok": False}
    priced = validate_and_price(run["proposal"])
    if not priced["ok"]:
        mark(order_id, "REJECTED", reason=priced["reason"])
        return {"ok": False}
    mark(order_id, "PROPOSED", items=priced["items"], total=priced["total"],
         message=priced["message"], summary=describe(priced["items"]))
    return priced


@durable_step
def release(ctx: StepContext) -> bool:
    bump("active", -1)
    return True


@durable_step
def clear_table_vm(ctx: StepContext, table_id: str, microvm_id: str) -> bool:
    update_item(f"table#{table_id}", {"microvm_id": None, "endpoint": None},
                condition="microvm_id = :cold", values={":cold": microvm_id})
    return True


@durable_step
def wait_customer(ctx: StepContext, order_id: str, callback_id: str) -> bool:
    update_item(f"order#{order_id}", {"confirm_callback": callback_id,
                                       "proposed_at": now_ms()})
    return True


@durable_step
def send_to_bar(ctx: StepContext, order_id: str, callback_id: str) -> bool:
    mark(order_id, "AT_BAR", bar_callback=callback_id, at_bar_at=now_ms())
    return True


@durable_step
def finish(ctx: StepContext, order_id: str, table_id: str, total: float) -> bool:
    mark(order_id, "READY", ready_at=now_ms())
    TABLE.update_item(Key={"pk": f"table#{table_id}"},
                      UpdateExpression="ADD tab_total :t, orders :one",
                      ExpressionAttributeValues={":t": Decimal(str(total)), ":one": 1})
    return True


@durable_step
def fail(ctx: StepContext, order_id: str, reason: str) -> bool:
    mark(order_id, "FAILED", reason=reason)
    return True


@durable_step
def cancel(ctx: StepContext, order_id: str, reason: str) -> bool:
    mark(order_id, "CANCELLED", reason=reason)
    return True


@durable_step
def remember(ctx: StepContext, vm: dict, job_id: str, items: list) -> bool:
    """Tell the table's VM about the confirmed order (wakes it if suspended)."""
    try:
        http_json(f"https://{vm['endpoint']}/remember", token_for(vm["microvm_id"]),
                  {"job_id": job_id, "order": {"items": items}}, timeout=10)
        return True
    except Exception:
        return False


def decode(result):
    if isinstance(result, (bytes, bytearray)):
        result = result.decode()
    if isinstance(result, str):
        try:
            return json.loads(result)
        except ValueError:
            return {}
    return result or {}


# ── the flow ──────────────────────────────────────────────────────────────────

@durable_execution
def handler(event: dict, context: DurableContext) -> dict:
    order_id = event["order_id"]
    order = context.step(load_order(order_id))

    vm = None
    if order["novm"]:
        # Degraded mode (admin switch): menu orders only, no AI, no VM.
        run = {"ok": True, "job_id": None,
               "proposal": {"items": [{"id": order["item_id"]}], "message": "Από το μενού."}}
    else:
        code = context.step(write_code(order_id, order["wish"], order["item_id"]))
        if not code["ok"]:
            context.step(release())
            return {"order_id": order_id, "status": "FAILED_AI"}

        vm = context.step(ensure_vm(order["table_id"]))
        if vm.get("ok") is False:
            context.step(fail(order_id, "Δεν ξεκίνησε MicroVM για το τραπέζι."))
            context.step(release())
            return {"order_id": order_id, "status": "FAILED_VM", "error": vm.get("error")}
        context.wait_for_condition(
            check=poll_vm,
            config=WaitForConditionConfig(
                wait_strategy=vm_strategy,
                initial_state={"microvm_id": vm["microvm_id"], "state": "UNKNOWN"}))

        run = context.step(run_code(order_id, vm, code["code"]))
        if run.get("vm_dead"):
            context.step(clear_table_vm(order["table_id"], vm["microvm_id"]))
    priced = context.step(price(order_id, run))
    context.step(release())  # the expensive part (AI + VM) is over
    if not priced["ok"]:
        return {"order_id": order_id, "status": "REJECTED"}

    # Wait for the customer (max 5 minutes). Nothing is billed while waiting.
    confirm = context.create_callback(
        name="customer-confirm", config=CallbackConfig(timeout=Duration.from_seconds(90)))
    context.step(wait_customer(order_id, confirm.callback_id))
    try:
        confirmed = decode(confirm.result()).get("confirmed")
    except CallbackError:  # timed out: the customer walked away
        confirmed = False
    if not confirmed:
        context.step(cancel(order_id, "Ακυρώθηκε ή δεν επιβεβαιώθηκε εγκαίρως."))
        return {"order_id": order_id, "status": "CANCELLED"}

    # Wait for the barista (max 30 minutes), so no execution waits forever.
    ready = context.create_callback(
        name="barista-ready", config=CallbackConfig(timeout=Duration.from_seconds(1800)))
    context.step(send_to_bar(order_id, ready.callback_id))
    try:
        answer = decode(ready.result())
    except CallbackError:
        answer = {"ready": False, "reason": "Η μπάρα δεν απάντησε. Πέρνα να ρωτήσεις."}
    if not answer.get("ready"):
        context.step(cancel(order_id, answer.get("reason") or "Ο barista δεν μπορεί να το φτιάξει."))
        return {"order_id": order_id, "status": "CANCELLED"}

    context.step(finish(order_id, order["table_id"], priced["total"]))
    if vm and run.get("job_id"):
        context.step(remember(vm, run["job_id"], priced["items"]))
    return {"order_id": order_id, "status": "READY", "total": priced["total"]}
