"""API: a plain Lambda behind an API Gateway HTTP API (payload format 2.0).

Pages:  /t/<token> (phone), /bar, /screen, /admin
Orders: POST /api/orders, GET /api/orders/<id>, POST /api/orders/<id>/confirm
Bar:    GET /api/bar, POST /api/bar/<id>/ready, POST /api/bar/menu/<item>
Screen: GET /api/screen
Admin:  GET /api/admin/state, POST /api/admin/{start,open,novm,wishes,kill-vms,reset,rotate/<table>}

Who is who:
  table   = sha256(token from the QR) looked up in DynamoDB, never a header value
  barista = X-Bar-Key header (or the admin key)
  admin   = X-Admin-Key header
"""

import base64
import hmac
import json
import os
import secrets
import time
import uuid

import boto3

import pages
from common import (TABLES, bump, delete_item, get_item, now_ms, put_item,
                    scan_prefix, token_hash, update_item)
from menu import ITEMS, current_menu

LAMBDA = boto3.client("lambda")
MICROVMS = boto3.client("lambda-microvms")
ORCHESTRATOR_FN = os.environ["ORCHESTRATOR_FN"]
SERVICE_HOST_FN = os.environ["SERVICE_HOST_FN"]
BAR_KEY = os.environ["BAR_KEY"]
ADMIN_KEY = os.environ["ADMIN_KEY"]
MAX_ACTIVE = int(os.environ.get("MAX_ACTIVE_ORDERS", "30"))
PER_SEAT = int(os.environ.get("ORDERS_PER_SEAT", "3"))
WISH_MAX = 300
CONFIRM_TIMEOUT_MS = 85_000    # just inside the orchestrator's 90 s callback timeout

_vm_cache = {"at": 0, "states": {}}


# ── plumbing ──────────────────────────────────────────────────────────────────

def respond(status, body, content_type="application/json"):
    if content_type == "application/json":
        body = json.dumps(body, ensure_ascii=False, default=str)
    return {"statusCode": status, "body": body,
            "headers": {"Content-Type": f"{content_type}; charset=utf-8",
                        "Cache-Control": "no-store",
                        "Referrer-Policy": "no-referrer"}}


def error(status, message):
    return respond(status, {"error": message})


def key_ok(given, expected):
    return bool(given) and hmac.compare_digest(given.encode(), expected.encode())


def table_from(headers):
    token = headers.get("x-table-token", "")
    if not 10 <= len(token) <= 64:
        return None
    link = get_item(f"tok#{token_hash(token)}")
    return link["table_id"] if link else None


def send_callback(callback_id, payload):
    LAMBDA.send_durable_execution_callback_success(
        CallbackId=callback_id, Result=json.dumps(payload).encode())


def public_order(o):
    keys = ("order_id", "status", "summary", "items", "total", "message", "reason", "code",
            "boot_ms", "vm_reused", "ai_ms", "vm_ms", "created_at", "proposed_at", "table_name")
    return {k: o.get(k) for k in keys if o.get(k) is not None}


# ── customers ─────────────────────────────────────────────────────────────────

def get_table(table_id):
    service = get_item("service") or {}
    orders = sorted((o for o in scan_prefix("order#") if o.get("table_id") == table_id),
                    key=lambda o: o["created_at"], reverse=True)[:5]
    return respond(200, {
        "table": {"id": table_id, "name": TABLES[table_id]["name"]},
        "service": {"status": service.get("status", "IDLE"), "ends_at": service.get("ends_at"),
                    "novm": bool(service.get("novm"))},
        "menu": [{"id": i["id"], "name": i["name"], "available": i["available"]}
                 for i in current_menu()],
        "orders": [public_order(o) for o in orders],
    })


def create_order(table_id, body):
    service = get_item("service") or {}
    if service.get("status") not in ("OPEN", "LAST_CALL"):
        return error(409, "Οι παραγγελίες είναι κλειστές αυτή τη στιγμή.")
    wish = (body.get("wish") or "").strip()
    item_id = body.get("item_id")
    if item_id is not None and item_id not in ITEMS:
        return error(400, "Άγνωστο ρόφημα.")
    if service.get("novm") and not item_id:
        return error(409, "Ο AI barista κάνει διάλειμμα. Διάλεξε από το μενού.")
    if not item_id and not 1 <= len(wish) <= WISH_MAX:
        return error(400, f"Γράψε τι θέλεις, έως {WISH_MAX} χαρακτήρες.")

    seats = TABLES[table_id]["seats"]
    counter = f"count#{service.get('window', 0)}#{table_id}"
    # ORDERS_PER_SEAT = 0: no per-table limit (still counted, for the screen and the logs).
    if not bump(counter, 1, seats * PER_SEAT if PER_SEAT > 0 else None):
        return error(429, "Το τραπέζι έφτασε το όριο παραγγελιών για αυτό το παράθυρο.")
    if not bump("active", 1, MAX_ACTIVE):
        bump(counter, -1)
        return error(429, "Ο barista είναι πνιγμένος. Δοκίμασε ξανά σε λίγα δευτερόλεπτα.")

    order_id = uuid.uuid4().hex[:12]
    put_item({"pk": f"order#{order_id}", "order_id": order_id, "table_id": table_id,
              "table_name": TABLES[table_id]["name"], "wish": wish, "item_id": item_id,
              "status": "THINKING", "created_at": now_ms()})
    try:
        LAMBDA.invoke(FunctionName=ORCHESTRATOR_FN, InvocationType="Event",
                      Payload=json.dumps({"order_id": order_id}).encode())
    except Exception:
        bump("active", -1)
        update_item(f"order#{order_id}", {"status": "FAILED", "reason": "Δεν ξεκίνησε η παραγγελία."})
        return error(502, "Κάτι πήγε στραβά. Δοκίμασε ξανά.")
    return respond(202, {"order_id": order_id})


def get_order(table_id, order_id):
    order = get_item(f"order#{order_id}")
    if not order or order["table_id"] != table_id:
        return error(404, "Δεν βρέθηκε η παραγγελία.")
    return respond(200, public_order(order))


def confirm_order(table_id, order_id, body):
    order = get_item(f"order#{order_id}")
    if not order or order["table_id"] != table_id:
        return error(404, "Δεν βρέθηκε η παραγγελία.")
    yes = bool(body.get("confirmed"))
    if yes and now_ms() - order.get("proposed_at", now_ms()) > CONFIRM_TIMEOUT_MS:
        yes = False
    # status first: the condition below refers to it as #k0 (see common.update_item)
    if not order.get("confirm_callback") or not update_item(
            f"order#{order_id}", {"status": "CONFIRMED" if yes else "CANCELLED"},
            condition="#k0 = :cprop", values={":cprop": "PROPOSED"}):
        return error(409, "Η παραγγελία δεν περιμένει επιβεβαίωση.")
    send_callback(order["confirm_callback"], {"confirmed": yes})
    return respond(200, {"status": "CONFIRMED" if yes else "CANCELLED"})


# ── barista ───────────────────────────────────────────────────────────────────

def bar_queue():
    orders = sorted((o for o in scan_prefix("order#") if o.get("status") == "AT_BAR"),
                    key=lambda o: o.get("at_bar_at", 0))
    return respond(200, {
        "orders": [{"order_id": o["order_id"], "table_name": o["table_name"],
                    "summary": o.get("summary"), "total": o.get("total"),
                    "at_bar_at": o.get("at_bar_at")} for o in orders],
        "menu": [{"id": i["id"], "name": i["name"], "available": i["available"]}
                 for i in current_menu()],
    })


def bar_ready(order_id, body):
    order = get_item(f"order#{order_id}")
    ready = bool(body.get("ready"))
    if not order or not order.get("bar_callback") or not update_item(
            f"order#{order_id}", {"status": "READY" if ready else "CANCELLED"},
            condition="#k0 = :cbar", values={":cbar": "AT_BAR"}):
        return error(409, "Η παραγγελία δεν είναι στη μπάρα.")
    reason = (body.get("reason") or "").strip()[:120]
    send_callback(order["bar_callback"], {"ready": ready, "reason": reason})
    return respond(200, {"ok": True})


def bar_menu(item_id, body):
    if item_id not in ITEMS:
        return error(404, "Άγνωστο ρόφημα.")
    off = set((get_item("avail") or {}).get("off", []))
    (off.discard if body.get("available") else off.add)(item_id)
    update_item("avail", {"off": sorted(off)})
    return respond(200, {"off": sorted(off)})


# ── screen ────────────────────────────────────────────────────────────────────

def table_vm_states():
    if time.time() - _vm_cache["at"] > 5:
        states = {}
        for t in scan_prefix("table#"):
            if t.get("microvm_id"):
                try:
                    states[t["pk"][6:]] = MICROVMS.get_microvm(
                        microvmIdentifier=t["microvm_id"])["state"]
                except Exception:
                    states[t["pk"][6:]] = "GONE"
        _vm_cache.update(at=time.time(), states=states)
    return _vm_cache["states"]


def screen():
    service = get_item("service") or {}
    orders = sorted(scan_prefix("order#"), key=lambda o: o["created_at"], reverse=True)
    states = table_vm_states()
    feed = []
    show_wishes = not service.get("hide_wishes")
    for o in orders[:8]:
        p = public_order(o)
        p.pop("message", None)
        # What the customer asked for, so the room sees request -> code -> drink.
        # The admin can hide it (button "Hide wishes") if something rude comes in.
        if show_wishes and o.get("wish"):
            p["wish"] = o["wish"][:140]
        elif o.get("item_id"):
            p["wish"] = "(από το μενού)"
        if p.get("code"):
            p["code"] = p["code"][:1500]
        feed.append(p)
    return respond(200, {
        "service": {"status": service.get("status", "IDLE"), "ends_at": service.get("ends_at"),
                    "window": service.get("window")},
        "now": now_ms(),
        "stats": {
            "orders": len(orders),
            "ready": sum(1 for o in orders if o.get("status") == "READY"),
            "rejected": sum(1 for o in orders if o.get("status") == "REJECTED"),
            "vms_running": sum(1 for s in states.values() if s == "RUNNING"),
            "vms_sleeping": sum(1 for s in states.values() if s in ("SUSPENDED", "SUSPENDING")),
        },
        "tables": [{"name": TABLES[t]["name"], "state": s} for t, s in sorted(states.items())],
        "feed": feed,
    })


# ── admin ─────────────────────────────────────────────────────────────────────

def admin_state():
    tables = {t["pk"][6:]: t for t in scan_prefix("table#")}
    states = table_vm_states()
    return respond(200, {
        "service": get_item("service") or {},
        "active": (get_item("active") or {}).get("n", 0),
        "tables": [{"id": tid, "name": cfg["name"], "seats": cfg["seats"],
                    "has_token": bool(tables.get(tid, {}).get("token_hash")),
                    "microvm_id": tables.get(tid, {}).get("microvm_id"),
                    "vm_state": states.get(tid),
                    "tab_total": tables.get(tid, {}).get("tab_total", 0),
                    "orders": tables.get(tid, {}).get("orders", 0)}
                   for tid, cfg in TABLES.items()],
    })


def admin_links(domain):
    """Current QR link per table, for the live /qr page (admin key only). Tokens are stored in
    clear next to the hash so the page can redraw the QR after any rotation."""
    tables = {t["pk"][6:]: t for t in scan_prefix("table#")}
    return respond(200, {"tables": [
        {"id": tid, "name": cfg["name"],
         "url": f"https://{domain}/t/{tables[tid]['token']}" if tables.get(tid, {}).get("token") else None}
        for tid, cfg in TABLES.items()]})


def admin_start(body):
    service = get_item("service") or {}
    if service.get("status") in ("STARTING", "OPEN", "LAST_CALL") and not body.get("force"):
        return error(409, "Οι παραγγελίες είναι ήδη ανοιχτές.")
    # run_id: an older service-host execution (closed early, then reopened) can't touch this evening
    run_id = uuid.uuid4().hex[:12]
    update_item("service", {"status": "STARTING", "started_at": now_ms(), "callback_id": None,
                            "run_id": run_id})
    LAMBDA.invoke(FunctionName=SERVICE_HOST_FN, InvocationType="Event",
                  Payload=json.dumps({"windows": int(body.get("windows", 1)), "run_id": run_id,
                                      "auto_open": bool(body.get("auto_open", True))}).encode())
    return respond(202, {"ok": True})


def admin_close():
    """Close the evening now. The sleeping service-host execution wakes up later, sees a
    different run_id and changes nothing."""
    update_item("service", {"status": "FINISHED", "ends_at": None, "callback_id": None, "run_id": None})
    return respond(200, {"ok": True})


def admin_open():
    service = get_item("service") or {}
    cb = service.get("callback_id")
    if not cb or not update_item("service", {"callback_id": None},
                                 condition="#k0 = :ccb", values={":ccb": cb}):
        return error(409, "Ο Service Host δεν περιμένει άνοιγμα τώρα.")
    send_callback(cb, {"open": True})
    return respond(200, {"ok": True})


def admin_kill_vms():
    killed = 0
    for t in scan_prefix("table#"):
        if t.get("microvm_id"):
            try:
                MICROVMS.terminate_microvm(microvmIdentifier=t["microvm_id"])
                killed += 1
            except Exception:
                pass
            update_item(t["pk"], {"microvm_id": None, "endpoint": None})
    return respond(200, {"terminated": killed})


def admin_reset():
    for prefix in ("order#", "count#"):
        for item in scan_prefix(prefix):
            delete_item(item["pk"])
    for pk in ("active", "avail", "service"):
        delete_item(pk)
    for t in scan_prefix("table#"):
        update_item(t["pk"], {"tab_total": 0, "orders": 0})
    return respond(200, {"ok": True})


def admin_rotate(table_id, domain):
    if table_id not in TABLES:
        return error(404, "Άγνωστο τραπέζι.")
    old = (get_item(f"table#{table_id}") or {}).get("token_hash")
    if old:
        delete_item(f"tok#{old}")
    token = secrets.token_urlsafe(16)
    put_item({"pk": f"tok#{token_hash(token)}", "table_id": table_id})
    update_item(f"table#{table_id}", {"token_hash": token_hash(token), "token": token,
                                       "name": TABLES[table_id]["name"],
                                       "seats": TABLES[table_id]["seats"]})
    return respond(200, {"table": table_id, "url": f"https://{domain}/t/{token}"})


# ── router ────────────────────────────────────────────────────────────────────

def handler(event, context):
    method = event["requestContext"]["http"]["method"]
    path = event.get("rawPath", "/").rstrip("/") or "/"
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode()
    try:
        body = json.loads(raw) if raw else {}
        if not isinstance(body, dict):
            body = {}
    except ValueError:
        return error(400, "Invalid JSON.")
    parts = path.strip("/").split("/")

    if method == "GET":
        if path == "/":
            return respond(200, pages.HOME, "text/html")
        if parts[0] == "t" and len(parts) == 2:
            return respond(200, pages.PHONE, "text/html")
        if path in ("/bar", "/screen", "/admin", "/qr"):
            return respond(200, getattr(pages, path[1:].upper()), "text/html")
        if path == "/api/screen":
            return screen()

    if parts[:2] == ["api", "orders"] or path == "/api/table":
        table_id = table_from(headers)
        if not table_id:
            return error(401, "Σκάναρε ξανά το QR του τραπεζιού σου.")
        if path == "/api/table" and method == "GET":
            return get_table(table_id)
        if len(parts) == 2 and method == "POST":
            return create_order(table_id, body)
        if len(parts) == 3 and method == "GET":
            return get_order(table_id, parts[2])
        if len(parts) == 4 and parts[3] == "confirm" and method == "POST":
            return confirm_order(table_id, parts[2], body)

    if parts[:2] == ["api", "bar"]:
        if not (key_ok(headers.get("x-bar-key"), BAR_KEY)
                or key_ok(headers.get("x-admin-key"), ADMIN_KEY)):
            return error(401, "Λάθος κλειδί barista.")
        if len(parts) == 2 and method == "GET":
            return bar_queue()
        if len(parts) == 4 and parts[2] == "menu" and method == "POST":
            return bar_menu(parts[3], body)
        if len(parts) == 4 and parts[3] == "ready" and method == "POST":
            return bar_ready(parts[2], body)

    if parts[:2] == ["api", "admin"]:
        if not key_ok(headers.get("x-admin-key"), ADMIN_KEY):
            return error(401, "Λάθος κλειδί admin.")
        action = parts[2] if len(parts) > 2 else ""
        if action == "state" and method == "GET":
            return admin_state()
        if action == "links" and method == "GET":
            return admin_links(event["requestContext"]["domainName"])
        if method == "POST":
            if action == "start":
                return admin_start(body)
            if action == "open":
                return admin_open()
            if action == "close":
                return admin_close()
            if action == "novm":
                update_item("service", {"novm": bool(body.get("on"))})
                return respond(200, {"novm": bool(body.get("on"))})
            if action == "wishes":
                update_item("service", {"hide_wishes": not body.get("show", True)})
                return respond(200, {"show": bool(body.get("show", True))})
            if action == "kill-vms":
                return admin_kill_vms()
            if action == "reset":
                return admin_reset()
            if action == "rotate" and len(parts) == 4:
                return admin_rotate(parts[3], event["requestContext"]["domainName"])

    return error(404, "Not found.")
