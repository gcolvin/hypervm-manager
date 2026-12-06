"""
Balances, charging and royalties: COMPAT.md section 9.
"""
import json


def rate(config, db, pair):
    """The number of units of the second currency per unit of the first,
    for a "FROM-TO" pair; the reverse pair inverted when only that one is
    configured (as the old convert_amount did); None when unknown."""
    a, _, b = pair.partition("-")
    if a == b:
        return 1.0
    reverse = b + "-" + a
    spec, invert = config["currency_exchange"].get(pair), 1
    if not spec:
        spec, invert = config["currency_exchange"].get(reverse), -1
    if not spec:
        return None
    if spec.get("type") == "fixed":
        r = float(spec.get("rate", 0))
        return r ** invert if r else None
    if spec.get("type") == "oracle":
        rows = {row["_id"]: float(row["rate"]) for row in db.exchange_rates()}
        if pair in rows:
            return rows[pair]
        if reverse in rows and rows[reverse]:
            return rows[reverse] ** -1
    return None


def convert(config, db, amount, src, dst):
    """COMPAT.md 8.5: int(rate * amount); 0 for an unknown pair."""
    r = rate(config, db, src + "-" + dst)
    if r is None:
        return 0
    return int(r * amount)


def total_in_hypc(config, db, currencies):
    """Every accepted currency of a balance, converted to HyPC and summed
    (COMPAT.md 7 step 12)."""
    total = 0
    for c in config["accepting_currencies"]:
        total += convert(config, db, currencies.get(c, 0), c, "HyPC")
    return total


def spend_plan(config, db, currencies, amount, spend_order):
    """Which currencies pay how much for `amount` HyPC units.  Returns
    the plan, or None when the balance does not cover it."""
    left = amount
    plan = {}
    order = list(spend_order) + [c for c in config["accepting_currencies"] if c not in spend_order]
    for c in order:
        if c in plan:
            continue
        bal = currencies.get(c, 0)
        if bal <= 0:
            continue
        worth = convert(config, db, bal, c, "HyPC")
        if worth >= left:
            need = convert(config, db, left, "HyPC", c)   # int(): rounds in the client's favour
            if need:
                plan[c] = min(need, bal)
            left = 0
        else:
            plan[c] = bal
            left -= worth
    return plan if left <= 0 else None


def charge(config, db, sender, value_used, spend_order, labels, slot, driver_name):
    """COMPAT.md 9.  Returns True when paid (or free), False when the
    balance does not cover it.  Books royalties on success."""
    used = int(value_used.get("HyPC", {}).get("used", 0) or 0)
    if used <= 0:
        return True
    plan = spend_plan(config, db, db.balance(sender), used, spend_order)
    if plan is None:
        return False
    if not db.decrease(sender, plan):
        return False
    book_royalties(config, db, labels or {}, used, driver_name, slot)
    return True


def book_royalties(config, db, labels, used, driver_name, slot=None):
    """royalty_fee is out of 1000 and goes to the matching royalty address;
    the rest is the node operator's."""
    fee = 0
    try:
        fee = int(labels.get("royalty_fee", 0) or 0)
    except ValueError:
        fee = 0
    royalty = used * fee // 1000 if fee > 0 else 0
    network = config["network"].lower()
    if royalty > 0:
        try:
            addresses = json.loads(labels.get("royalty_addresses", "[]") or "[]")
        except ValueError:
            addresses = []
        paid = False
        for a in addresses:
            if a.get("driver") == driver_name and a.get("network", network) == network:
                db.add_royalty(a.get("address", ""), driver_name, network, "HyPC", royalty, slot)
                paid = True
                break
        if not paid:
            royalty = 0
    db.add_royalty("NODE_OPERATOR", driver_name, network, "HyPC", used - royalty, slot)
