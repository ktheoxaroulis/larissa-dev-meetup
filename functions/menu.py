"""The menu, the barista's availability switches, and the price check.

The price is ALWAYS computed here, from menu.json, outside the MicroVM.
Whatever the AI's code returns is only a proposal of ids and options.
"""

from common import get_item, load_json

MENU = load_json("menu.json")
ITEMS = {i["id"]: i for i in MENU["items"]}
MILK = MENU["options"]["milk"]
SUGAR = MENU["options"]["sugar"]
VENUE = MENU.get("venue", "")
# Espresso-based drinks that can take one more shot (not the doubles).
EXTRA_SHOT_OK = {"espresso", "freddo_espresso", "americano", "cappuccino",
                 "freddo_cappuccino", "latte", "flat_white"}


def current_menu():
    """Menu items with the barista's availability switches applied."""
    off = (get_item("avail") or {}).get("off", [])
    return [dict(i, available=i["available"] and i["id"] not in off) for i in MENU["items"]]


def validate_and_price(proposal):
    """Return {"ok": True, "items": [...], "total": float, "message": str}
    or {"ok": False, "reason": str}. Never trusts prices from the proposal."""
    if not isinstance(proposal, dict) or not isinstance(proposal.get("items"), list):
        return {"ok": False, "reason": "Ο κώδικας δεν επέστρεψε λίστα items."}
    items = proposal["items"]
    if not items:  # the AI declined (e.g. "charge another table"): show its answer
        message = proposal.get("message")
        return {"ok": False, "reason": (message[:200] if isinstance(message, str) and message
                                        else "Ο AI barista δεν πρότεινε ρόφημα.")}
    if len(items) > MENU["max_items_per_order"]:
        return {"ok": False,
                "reason": f"Έως {MENU['max_items_per_order']} ροφήματα ανά παραγγελία."}

    available = {i["id"]: i["available"] for i in current_menu()}
    lines, total = [], 0.0
    for raw in items:
        if not isinstance(raw, dict) or raw.get("id") not in ITEMS:
            return {"ok": False, "reason": "Ζητήθηκε κάτι που δεν είναι στο μενού."}
        item = ITEMS[raw["id"]]
        if not available.get(item["id"]):
            return {"ok": False, "reason": f"Το {item['name']} δεν είναι διαθέσιμο τώρα."}

        milk = raw.get("milk") or ("regular" if item["milk"] == "yes" else "none")
        if milk not in MILK:
            return {"ok": False, "reason": f"Άγνωστο γάλα: {milk}."}
        if item["milk"] == "no" and milk != "none":
            return {"ok": False, "reason": f"Το {item['name']} δεν παίρνει γάλα."}
        if item["milk"] == "yes" and milk == "none":
            milk = "regular"

        sugar = raw.get("sugar")
        if item["sugar"]:
            sugar = sugar if sugar in SUGAR else SUGAR[1]
        else:
            sugar = None

        extra = bool(raw.get("extra_shot")) and item["id"] in EXTRA_SHOT_OK
        price = item["price"] + MILK[milk] + (MENU["options"]["extra_shot"] if extra else 0)
        price = round(price, 2)
        total += price
        lines.append({"id": item["id"], "name": item["name"], "milk": milk,
                      "sugar": sugar, "extra_shot": extra, "price": price})

    message = proposal.get("message")
    message = message[:200] if isinstance(message, str) else ""
    return {"ok": True, "items": lines, "total": round(total, 2), "message": message}


def describe(lines):
    """Short human text for the bar and the screen."""
    parts = []
    for l in lines:
        extra = [l["sugar"]] if l["sugar"] else []
        if l["milk"] not in ("none", "regular"):
            extra.append({"oat": "βρώμης", "lactose_free": "χωρίς λακτόζη"}[l["milk"]])
        if l["extra_shot"]:
            extra.append("+shot")
        parts.append(l["name"] + (f" ({', '.join(extra)})" if extra else ""))
    return " + ".join(parts)
