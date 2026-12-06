"""
Nonces and signatures: COMPAT.md sections 5 and 6, byte for byte.

A client fetches a nonce (the hash of a string the node keeps), signs
either the nonce (protocol 1) or a message built from the request
(protocol 2), and sends both as headers.  On success the node stores a
new nonce and tells the client its hash in the `next_nonce` header.
"""
import hashlib
import random
import re
import time

SIGNED_HEADER_PATTERNS = [re.compile(p) for p in
                          (r"^tx-", r"^currency-type$", r"^cost_only$", r"^cost-only$",
                           r"^ispublic$", r"^aim-header-")]
UNSIGNED_HEADERS = ("tx-signature", "tx-signed-headers")


def hn(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def generate_nonce(sender, num):
    return "HYPC_" + sender + "_" + str(num) + "_" + str(random.random()) + "_" + str(time.time())


def nonce_message(db, sender):
    """The hash the client gets from /nonce.  Creates a nonce when the
    sender has none.  (COMPAT.md 3.3, 5)"""
    stored = db.get_nonce(sender)
    if not stored:
        stored = generate_nonce(sender, 0)
        db.set_nonce(sender, stored)
    return hn(stored)


def protocol2_message(header_list, method, uri, body, exclude=()):
    """The protocol-2 message (COMPAT.md 6.2).  header_list: (lower-case
    name, value) pairs in request order, duplicates included.  exclude:
    more header names to leave out (COMPAT.md 14.3.2).
    Returns (message, has_nonce)."""
    message = "AIM ProtocolV2 Signature:\n" + method.upper() + "\n" + uri + "\n"
    first = {}
    for name, value in header_list:
        first.setdefault(name, value)
    has_nonce = False
    for name in sorted(n for n, _ in header_list):
        if name in UNSIGNED_HEADERS or name in exclude:
            continue
        if any(p.match(name) for p in SIGNED_HEADER_PATTERNS):
            message += name + ": " + first[name] + "\n"
            if name == "tx-nonce":
                has_nonce = True
    if body:
        message += "hash-body: " + hashlib.sha256(body).hexdigest()
    return message, has_nonce


def recover_eip191(message, signature_hex):
    """The address that signed `message` EIP-191 style, lower-cased, or None."""
    try:
        from eth_account import Account
        from eth_account.messages import encode_defunct
        sig = bytes.fromhex(signature_hex.replace("0x", ""))
        return Account.recover_message(encode_defunct(text=message), signature=sig).lower()
    except Exception:
        return None


def verify_eip191(sender, message, signature_hex):
    addr = recover_eip191(message, signature_hex)
    return addr is not None and addr == (sender or "").lower()


def verify(db, driver, tx, method, uri, body):
    """COMPAT.md 5 and 6.  tx is the parsed transaction (drivers.parse).
    Returns {"signature_valid": True, "next_nonce", "message", "signature",
    "sender", "protocol"} or {"error": text, "next_nonce"}."""
    result = driver.verify_request(db, tx, method, uri, body)
    if result is not None:                    # a driver that does its own checking
        return result

    sender = tx["sender"]
    nonce_sent = tx["nonce"]
    signature = tx["signature"]
    protocol = tx["protocol"]
    header_list = tx["raw_headers"]

    if protocol == "1":
        message, valid_message = nonce_sent, True
    elif protocol == "2":
        message, valid_message = protocol2_message(header_list, method, uri, body)
    else:
        return {"error": "Unsupported tx-protocol: [" + str(protocol) + "]",
                "next_nonce": nonce_message(db, sender) if sender else ""}

    stored = db.get_nonce(sender) if sender else None
    if not stored or hn(stored) != nonce_sent:
        return {"error": "Invalid nonce: [" + nonce_sent + "]",
                "next_nonce": hn(stored) if stored else (nonce_message(db, sender) if sender else "")}

    ok = valid_message and driver.verify_signature(sender, message, signature)
    if not ok and protocol == "2":
        # The 2026 client leaves tx-id and tx-value out of the message
        # (COMPAT.md 14.3.2).  Accept that form too.
        alt, valid_alt = protocol2_message(header_list, method, uri, body,
                                           exclude=("tx-id", "tx-value"))
        if alt != message and valid_alt and driver.verify_signature(sender, alt, signature):
            message, ok = alt, True
    if not ok:
        # The old node echoed every request header here (COMPAT.md 13.8);
        # the headers are left out, the rest of the text is the same.
        shown = {k: v for k, v in tx.items() if k != "raw_headers"}
        return {"error": "Signature invalid for nonce\nexpected message: " + message
                         + "\nsender: " + sender + "\nsignature: " + signature
                         + "\ntx_obj " + repr(shown),
                "next_nonce": hn(stored)}

    number = int(stored.split("_")[2])
    new = generate_nonce(sender, number + 1)
    db.set_nonce(sender, new)
    return {"signature_valid": True, "next_nonce": hn(new), "message": message,
            "signature": signature, "sender": sender, "protocol": protocol}
