"""
Configuration: a JSON file over defaults.

    python3 -m manager --config path/to/config.json      # default: ./config.json

Every key below may appear in the file.  The old node read YAML; the
keys are the old names where the old UI reads them back (COMPAT.md 11,
`/config`).  Paths may start with `~`.
"""
import copy
import hashlib
import json
import os

DEFAULTS = {
    # identity
    "node_name": "Hypercycle Node",
    "node_address": "localhost:8000",     # host:port other nodes and the merklizer use
    "node_id": None,                      # default: first 16 hex of sha256(node_address)
    "network": "testnet",                 # "mainnet" needs a license for /aim calls
    "priority": 0,
    # listeners
    "node_port": 8000,
    "admin_port": 8005,
    "bind_public": "0.0.0.0",
    "bind_admin": "127.0.0.1",
    # files
    "config_dir": "~/.hypervm-manager",   # signing.pem, setup.json, manager.db, logs
    # AIMs: slot -> where the AIM listens.  A slot's port on the node is
    # aim_start_port + slot, as in the old node; "address" is where the
    # manager actually connects (a container, a process, another host).
    "aim_start_port": 9000,
    "aim_end_port": 9100,
    "aims": {
        # "0": {"address": "127.0.0.1:4000", "image_name": "reference-aim",
        #       "image_tag": "0.1", "labels": {}, "uri_cost": {}}
    },
    # payments
    "payment_engine": {"driver": "null", "address": "null"},
    "accepting_currencies": ["HyPC", "USDC"],
    "currency_exchange": {
        "USD-HyPC": {"type": "fixed", "rate": 1.0},
        "USDC-HyPC": {"type": "fixed", "rate": 1.0},
    },
    "grace_period": 31536000,
    "royalty_threshold": 50000000,
    # the network
    "seed_hosts": [],
    "merklizer_host": None,               # e.g. "merklizer.example:8080"; None: no posting
    "basic_info": False,
    # the VM (step 4): where hypervm listens, and the price of a run
    "hypervm": {
        "address": "/tmp/hypervm.sock",   # a socket path, or "host:port"
        "vm": "python",
        "timeout": 60,
        "price": {"per_call": 1, "per_second": 1000},   # units of 10^-6 HyPC
    },
    # loops (seconds); 0 disables a loop
    "loops": {
        "aim_health": 30,
        "gossip": 60,
        "merkle": 60,
        "passive_receipts": 60,
        "monitor": 60,
        "oracle": 0,
        "royalty": 0,
        "upgrade": 0,
        "health": 0,
        "deposits": 0,
    },
    # the license freelancing feature of the old node; off
    "license_freelancing": {"enabled": False},
}

VERSION = "0.4.8"            # the node version we are a drop-in for (COMPAT.md 3.1)
MANAGER_VERSION = "0.1.0"    # this program


class Config:
    def __init__(self, path=None, overrides=None):
        self.path = os.path.expanduser(path) if path else None
        self.data = copy.deepcopy(DEFAULTS)
        if self.path and os.path.exists(self.path):
            with open(self.path) as f:
                self.merge(json.load(f))
        if overrides:
            self.merge(overrides)
        if not self.data.get("node_id"):
            self.data["node_id"] = hashlib.sha256(
                str(self.data["node_address"]).encode("utf-8")).hexdigest()[:16]
        self.config_dir = os.path.expanduser(self.data["config_dir"])
        os.makedirs(self.config_dir, exist_ok=True)

    def merge(self, other):
        """Dicts one level deep merge; everything else replaces."""
        for k, v in other.items():
            if isinstance(v, dict) and isinstance(self.data.get(k), dict) and k != "aims":
                self.data[k].update(v)
            else:
                self.data[k] = v

    def __getitem__(self, key):
        return self.data[key]

    def get(self, key, default=None):
        return self.data.get(key, default)

    def file(self, name):
        return os.path.join(self.config_dir, name)

    def save(self):
        if self.path:
            with open(self.path, "w") as f:
                json.dump(self.data, f, indent=2, sort_keys=True)
                f.write("\n")

    def summary(self):
        """What the admin route /config returns: the whole configuration
        with no secrets in it (there are none; the keys live in files)."""
        s = copy.deepcopy(self.data)
        s["version"] = VERSION
        s["manager_version"] = MANAGER_VERSION
        return s
