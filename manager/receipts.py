"""
Computation receipts: COMPAT.md section 10, byte for byte, and the new
receipt for VM runs (COMPAT.md section 15).

canonical_json here equals the Python `canonicaljson` package's
encode_canonical_json (checked): keys sorted, no spaces, UTF-8.
"""
import hashlib
import json
import os
import struct
import threading
import time
import urllib.request

_counter = [int.from_bytes(os.urandom(3), "big")]
_counter_lock = threading.Lock()


def canonical_json(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def sha256(data):
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def object_id():
    """A BSON ObjectId as a 24-hex string: 4 bytes of time, 5 random
    bytes, a 3-byte counter.  The old node put a fresh one in each
    receipt as a salt; nothing reads it back."""
    with _counter_lock:
        _counter[0] = (_counter[0] + 1) & 0xFFFFFF
        c = _counter[0]
    return (struct.pack(">I", int(time.time())) + os.urandom(5) + c.to_bytes(3, "big")).hex()


# ---- the old receipt (COMPAT.md 10.1) -----------------------------------------

def legacy_receipt(keys, node_address, slot, aim_seg, nonce, driver, input_headers,
                   body_length, status_code, response_headers, response_text):
    input_msg = "\n".join([
        node_address + "/" + str(slot) + "/" + aim_seg,
        nonce,
        driver,
        object_id(),
        canonical_json(input_headers).decode("utf-8"),
        str(body_length),
    ])
    output_msg = "\n".join([
        str(status_code),
        canonical_json(dict(response_headers)).decode("utf-8"),
        str(len(response_text)),
    ])
    return _finish(keys, input_msg, output_msg)


def passive_receipt(keys, node_address, slot, uri, status_code, response_headers,
                    response_text):
    """COMPAT.md 10.2."""
    import random
    timestamp = time.time()
    input_msg = "\n".join([
        node_address + "/" + str(slot) + "/" + uri,
        canonical_json({"passive": True}).decode("utf-8"),
        sha256(str(random.random())),
        json.dumps({"timestamp": timestamp}),
    ])
    output_msg = "\n".join([
        str(status_code),
        canonical_json(dict(response_headers)).decode("utf-8"),
        response_text,
    ])
    return _finish(keys, input_msg, output_msg)


def _finish(keys, input_msg, output_msg):
    input_hash = sha256(input_msg)
    output_hash = sha256(output_msg)
    compute_message = input_hash + " " + output_hash
    compute_hash = sha256(compute_message)
    worker_sig = [keys.public_hex, keys.sign_legacy(compute_hash.encode("utf-8"))]
    return {
        "_id": compute_hash,
        "input_hash": input_hash,
        "output_hash": output_hash,
        "compute_hash": compute_hash,
        "input_msg": input_msg,
        "output_msg": output_msg,
        "compute_msg": compute_message,
        "worker_sig": worker_sig,
        "timestamp": time.time(),
    }


def verify_legacy(doc, keys_class):
    """Check a stored proof (COMPAT.md 10.3) with no key but the one in it.
    keys_class: the Keys class (for verify_legacy).  Returns True/False."""
    input_hash = sha256(doc["input_message"])
    output_hash = sha256(doc["output_message"])
    if doc["compute_message"] != input_hash + " " + output_hash:
        return False
    if doc["_id"] != sha256(doc["compute_message"]):
        return False
    pub, sig = doc["worker_signature"]
    return keys_class.verify_legacy(pub, sig, doc["_id"].encode("utf-8"))


# ---- the stored proof (COMPAT.md 10.3) ----------------------------------------

def proof(receipt, node_address, license_number, share_number, value_used,
          signature_verification):
    return {
        "_id": receipt["compute_hash"],
        "timestamp": receipt["timestamp"],
        "compute_message": receipt["compute_msg"],
        "worker_signature": receipt["worker_sig"],
        "input_message": receipt["input_msg"],
        "output_message": receipt["output_msg"],
        "node": {"address": node_address, "license": license_number, "share": share_number},
        "value_used": value_used,
        "input_signature": {
            "message": signature_verification.get("message", ""),
            "signature": signature_verification.get("signature", ""),
            "sender": signature_verification.get("sender", ""),
            "protocol_version": signature_verification.get("protocol", ""),
        },
        "posted": False,
    }


# ---- the new receipt for VM runs (COMPAT.md 15) ------------------------------

def vm_receipt(keys, node_address, sender, nonce, vm, code, stdin, result, value_used,
               signature_verification, started, finished):
    """A receipt over a hypervm Result.  Deterministic ECDSA over SHA-256;
    the signed data is the canonical JSON of the receipt without `signature`."""
    doc = {
        "version": 1,
        "kind": "vm",
        "node": node_address,
        "worker": keys.public_hex,
        "sender": sender,
        "nonce": nonce,
        "vm": vm,
        "code_hash": sha256(code),
        "code_length": len(code.encode("utf-8")),
        "stdin_hash": sha256(stdin),
        "stdin_length": len(stdin.encode("utf-8")),
        "started": started,
        "finished": finished,
        "result": {
            "exit": result.exit,
            "signal": result.signal,
            "timed_out": result.timed_out,
            "cpu_limit": result.cpu_limit,
            "truncated": result.truncated,
            "stdout_hash": sha256(result.stdout),
            "stdout_length": len(result.stdout.encode("utf-8")),
            "stderr_hash": sha256(result.stderr),
            "stderr_length": len(result.stderr.encode("utf-8")),
        },
        "value_used": value_used,
        "input_signature": {
            "message": signature_verification.get("message", ""),
            "signature": signature_verification.get("signature", ""),
            "protocol_version": signature_verification.get("protocol", ""),
        },
    }
    doc["_id"] = sha256(canonical_json(doc))
    doc["signature"] = keys.sign(doc["_id"].encode("utf-8"))
    return doc


def verify_vm(doc, keys_class):
    body = {k: v for k, v in doc.items() if k not in ("_id", "signature", "posted")}
    if doc["_id"] != sha256(canonical_json(body)):
        return False
    return keys_class.verify(doc["worker"], doc["signature"], doc["_id"].encode("utf-8"))


# ---- posting to the merklizer (COMPAT.md 10.3) -------------------------------

def post_to_merklizer(keys, driver_sign, merklizer_host, license_number, data, block_hash,
                      timeout=20):
    """One post: data with its computations; signed by the node key."""
    data_hash = sha256(canonical_json(data))
    message = data_hash + ";" + block_hash
    sig = keys.sign_legacy(message.encode("utf-8"))
    payload = json.dumps({"data": data, "data_hash": data_hash, "sig": sig,
                          "block_hash": block_hash}).encode("utf-8")
    req = urllib.request.Request("http://" + merklizer_host + "/hash/" + str(license_number),
                                 data=payload, method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8") or "{}")
