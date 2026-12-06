"""
The node's state, in one SQLite file.  The old node used MongoDB; the
collections of COMPAT.md map to the tables here one to one.

Every method takes and releases the one lock, so a read-modify-write such
as a charge is atomic with respect to the other threads.
"""
import json
import sqlite3
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS balances (
    sender      TEXT PRIMARY KEY,
    currencies  TEXT NOT NULL DEFAULT '{}',   -- JSON {"HyPC": units, ...}
    nonce       TEXT                          -- the stored nonce string (COMPAT.md 5)
);
CREATE TABLE IF NOT EXISTS transactions (     -- processed deposits
    id          TEXT PRIMARY KEY,
    sender      TEXT, origin TEXT, value INTEGER, currency_type TEXT, driver TEXT,
    processed   INTEGER NOT NULL DEFAULT 0,
    registered_time REAL, message TEXT, status TEXT
);
CREATE TABLE IF NOT EXISTS deposit_transactions (   -- pending deposits
    id          TEXT PRIMARY KEY,
    sender      TEXT, value INTEGER, currency_type TEXT, driver TEXT,
    status      TEXT NOT NULL DEFAULT 'pending',
    registered_time REAL, message TEXT, headers TEXT
);
CREATE TABLE IF NOT EXISTS computations (     -- receipts (COMPAT.md 10.3)
    id          TEXT PRIMARY KEY,
    timestamp   REAL,
    document    TEXT NOT NULL,                -- the whole proof as JSON
    posted      INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS nodes (            -- the gossip table
    address     TEXT PRIMARY KEY,
    info        TEXT,                         -- the node's /info as JSON
    network     TEXT,
    status      TEXT,
    last_updated REAL NOT NULL DEFAULT 0,
    dead_count  INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS royalties (
    address     TEXT, driver TEXT, network TEXT, currency TEXT, slot INTEGER,
    amount      INTEGER NOT NULL DEFAULT 0, calls INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (address, driver, network, currency, slot)
);
CREATE TABLE IF NOT EXISTS notifications (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    time        REAL, kind TEXT, data TEXT, read INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS exchange_rates (
    id          TEXT PRIMARY KEY,             -- "USD-HyPC"
    rate        REAL, last_updated REAL, network TEXT
);
"""


class DB:
    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.executescript(SCHEMA)

    def close(self):
        with self.lock:
            self.conn.close()

    # ---- balances and nonces (COMPAT.md 5, 9) ----------------------------------

    def balance(self, sender):
        """The sender's currencies dict, or {} (COMPAT.md 3.5)."""
        with self.lock:
            row = self.conn.execute("SELECT currencies FROM balances WHERE sender=?",
                                    (sender,)).fetchone()
            return json.loads(row["currencies"]) if row else {}

    def get_nonce(self, sender):
        with self.lock:
            row = self.conn.execute("SELECT nonce FROM balances WHERE sender=?",
                                    (sender,)).fetchone()
            return row["nonce"] if row else None

    def set_nonce(self, sender, nonce):
        with self.lock:
            self.conn.execute(
                "INSERT INTO balances (sender, nonce) VALUES (?, ?) "
                "ON CONFLICT(sender) DO UPDATE SET nonce=excluded.nonce", (sender, nonce))

    def increase(self, sender, currency, amount):
        with self.lock:
            cur = self.balance(sender)
            cur[currency] = cur.get(currency, 0) + amount
            self.conn.execute(
                "INSERT INTO balances (sender, currencies) VALUES (?, ?) "
                "ON CONFLICT(sender) DO UPDATE SET currencies=excluded.currencies",
                (sender, json.dumps(cur)))
            return cur

    def decrease(self, sender, plan):
        """plan: {currency: amount}.  All or nothing: True when every
        currency covered its amount, else False and nothing changes."""
        with self.lock:
            cur = self.balance(sender)
            for c, amt in plan.items():
                if cur.get(c, 0) < amt:
                    return False
            for c, amt in plan.items():
                cur[c] = cur.get(c, 0) - amt
            self.conn.execute("UPDATE balances SET currencies=? WHERE sender=?",
                              (json.dumps(cur), sender))
            return True

    def all_balances(self):
        with self.lock:
            return [{"_id": r["sender"], "currencies": json.loads(r["currencies"])}
                    for r in self.conn.execute(
                        "SELECT sender, currencies FROM balances WHERE currencies != '{}'")]

    # ---- deposits (COMPAT.md 3.4, 3.5) ------------------------------------------

    def transaction(self, txid):
        with self.lock:
            r = self.conn.execute("SELECT * FROM transactions WHERE id=?", (txid,)).fetchone()
            return dict(r) if r else None

    def record_transaction(self, txid, tx, processed, message, status="valid"):
        with self.lock:
            self.conn.execute(
                "INSERT OR REPLACE INTO transactions (id, sender, origin, value, currency_type,"
                " driver, processed, registered_time, message, status)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (txid, tx.get("sender"), tx.get("origin"), tx.get("value", 0),
                 tx.get("currency_type"), tx.get("driver"), 1 if processed else 0,
                 time.time(), message, status))

    def transactions(self, sender=None, status=None, txid=None, sort=-1, page=1, page_size=10):
        where, args = [], []
        if sender is not None:
            where.append("sender=?"); args.append(sender)
        if status is not None:
            where.append("status=?"); args.append(status)
        if txid is not None:
            where.append("id=?"); args.append(txid)
        sql = "SELECT * FROM transactions" + (" WHERE " + " AND ".join(where) if where else "")
        sql += " ORDER BY registered_time " + ("DESC" if int(sort) < 0 else "ASC")
        with self.lock:
            rows = [dict(r) for r in self.conn.execute(sql, args)]
        total = len(rows)
        start = (max(int(page), 1) - 1) * int(page_size)
        return rows[start:start + int(page_size)], total

    def register_pending(self, txid, tx, headers, message):
        with self.lock:
            if self.conn.execute("SELECT 1 FROM deposit_transactions WHERE id=?",
                                 (txid,)).fetchone():
                return ""
            self.conn.execute(
                "INSERT INTO deposit_transactions (id, sender, value, currency_type, driver,"
                " status, registered_time, message, headers) VALUES (?,?,?,?,?,?,?,?,?)",
                (txid, tx.get("sender"), tx.get("value", 0), tx.get("currency_type"),
                 tx.get("driver"), "pending", time.time(), message,
                 json.dumps(dict(headers))))
            return "Deposit registered: Waiting for confirmation"

    def pending(self, sender=None, status=None, txid=None, sort=-1, page=1, page_size=10):
        where, args = [], []
        if sender is not None:
            where.append("sender=?"); args.append(sender)
        if status is not None:
            where.append("status=?"); args.append(status)
        if txid is not None:
            where.append("id=?"); args.append(txid)
        sql = "SELECT id, sender, value, currency_type, driver, status, registered_time, message" \
              " FROM deposit_transactions" + (" WHERE " + " AND ".join(where) if where else "")
        sql += " ORDER BY registered_time " + ("DESC" if int(sort) < 0 else "ASC")
        with self.lock:
            rows = [dict(r) for r in self.conn.execute(sql, args)]
        total = len(rows)
        start = (max(int(page), 1) - 1) * int(page_size)
        return rows[start:start + int(page_size)], total

    def set_pending_status(self, txid, status, message=None):
        with self.lock:
            self.conn.execute("UPDATE deposit_transactions SET status=?, message=COALESCE(?, message)"
                              " WHERE id=?", (status, message, txid))

    def latest_valid(self, sender, limit=5):
        """[[txid, registered_time], ...], newest first (COMPAT.md 3.5)."""
        with self.lock:
            return [[r["id"], r["registered_time"]] for r in self.conn.execute(
                "SELECT id, registered_time FROM deposit_transactions WHERE sender=? AND"
                " status='valid' ORDER BY registered_time DESC LIMIT ?", (sender, limit))]

    # ---- receipts (COMPAT.md 10.3) ----------------------------------------------

    def store_computation(self, doc):
        with self.lock:
            self.conn.execute(
                "INSERT OR REPLACE INTO computations (id, timestamp, document, posted)"
                " VALUES (?,?,?,0)", (doc["_id"], doc.get("timestamp", doc.get("finished")),
                                      json.dumps(doc)))

    def computation(self, cid):
        with self.lock:
            r = self.conn.execute("SELECT document FROM computations WHERE id=?", (cid,)).fetchone()
            return json.loads(r["document"]) if r else None

    def unposted_computations(self):
        with self.lock:
            return [json.loads(r["document"]) for r in self.conn.execute(
                "SELECT document FROM computations WHERE posted=0 ORDER BY timestamp")]

    def mark_posted(self, ids):
        with self.lock:
            self.conn.executemany("UPDATE computations SET posted=1 WHERE id=?",
                                  [(i,) for i in ids])

    def computations(self, limit=100):
        with self.lock:
            return [json.loads(r["document"]) for r in self.conn.execute(
                "SELECT document FROM computations ORDER BY timestamp DESC LIMIT ?", (limit,))]

    # ---- nodes (COMPAT.md 3.7, 12) ----------------------------------------------

    def node_addresses(self, network=None):
        with self.lock:
            if network is None:
                rows = self.conn.execute("SELECT address FROM nodes")
            else:
                rows = self.conn.execute("SELECT address FROM nodes WHERE network=?", (network,))
            return [r["address"] for r in rows]

    def add_node(self, address):
        with self.lock:
            self.conn.execute(
                "INSERT INTO nodes (address, last_updated, status, dead_count) VALUES (?,0,NULL,0)"
                " ON CONFLICT(address) DO UPDATE SET status=NULL, dead_count=0", (address,))

    def nodes(self):
        with self.lock:
            return [dict(r) for r in self.conn.execute("SELECT * FROM nodes")]

    def update_node(self, address, info=None, status=None, dead_count=None):
        with self.lock:
            if info is not None:
                self.conn.execute("UPDATE nodes SET info=?, network=?, status=?, last_updated=?,"
                                  " dead_count=0 WHERE address=?",
                                  (json.dumps(info), info.get("network"), status, time.time(),
                                   address))
            else:
                self.conn.execute("UPDATE nodes SET status=?, last_updated=?, dead_count=?"
                                  " WHERE address=?", (status, time.time(), dead_count, address))

    def remove_node(self, address):
        with self.lock:
            self.conn.execute("DELETE FROM nodes WHERE address=?", (address,))

    def oldest_node(self):
        with self.lock:
            r = self.conn.execute("SELECT * FROM nodes ORDER BY last_updated LIMIT 1").fetchone()
            return dict(r) if r else None

    # ---- royalties, notifications, rates ----------------------------------------

    def add_royalty(self, address, driver, network, currency, amount, slot=None):
        with self.lock:
            self.conn.execute(
                "INSERT INTO royalties (address, driver, network, currency, slot, amount, calls)"
                " VALUES (?,?,?,?,?,?,1) ON CONFLICT(address, driver, network, currency, slot)"
                " DO UPDATE SET amount=amount+excluded.amount, calls=calls+1",
                (address, driver, network, currency, -1 if slot is None else int(slot), amount))

    def royalties(self, address=None, driver=None, network=None):
        where, args = [], []
        if address is not None:
            where.append("address=?"); args.append(address)
        if driver is not None:
            where.append("driver=?"); args.append(driver)
        if network is not None:
            where.append("network=?"); args.append(network)
        sql = "SELECT address, driver, network, currency AS currency_type, slot, amount, calls" \
              " FROM royalties" + (" WHERE " + " AND ".join(where) if where else "")
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args)]

    def notify(self, kind, data):
        with self.lock:
            self.conn.execute("INSERT INTO notifications (time, kind, data) VALUES (?,?,?)",
                              (time.time(), kind, json.dumps(data)))

    def notifications(self, page=1, page_size=10):
        with self.lock:
            rows = [dict(r) for r in self.conn.execute(
                "SELECT * FROM notifications ORDER BY id DESC")]
        for r in rows:
            r["data"] = json.loads(r["data"]) if r["data"] else None
            r["read"] = bool(r["read"])
        total = len(rows)
        start = (max(int(page), 1) - 1) * int(page_size)
        return rows[start:start + int(page_size)], total

    def mark_notifications(self, ids, read):
        with self.lock:
            if ids == "all":
                self.conn.execute("UPDATE notifications SET read=?", (1 if read else 0,))
            else:
                self.conn.executemany("UPDATE notifications SET read=? WHERE id=?",
                                      [(1 if read else 0, int(i)) for i in ids])

    def exchange_rates(self):
        with self.lock:
            return [dict(r) for r in self.conn.execute(
                "SELECT id AS _id, rate, last_updated, network FROM exchange_rates LIMIT 100")]

    def set_exchange_rate(self, pair, rate, network):
        with self.lock:
            self.conn.execute("INSERT OR REPLACE INTO exchange_rates (id, rate, last_updated,"
                              " network) VALUES (?,?,?,?)", (pair, rate, time.time(), network))
