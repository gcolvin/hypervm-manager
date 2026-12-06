"""
Logs: one file per name under <config_dir>/logs, and the tail of each in
memory for the admin route /logs (COMPAT.md 11).  The names are the old
node's, which the admin UI asks for by name.
"""
import os
import sys
import threading
import time
from collections import deque

NAMES = ("server", "admin", "merkle", "aim_service", "replication", "network", "monitor")


def asctime(t=None):
    t = time.time() if t is None else t
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t)) + ",%03d" % int((t % 1) * 1000)


class Logger:
    def __init__(self, directory, keep=2000, echo=True):
        self.directory = directory
        os.makedirs(directory, exist_ok=True)
        self.keep = keep
        self.echo = echo
        self.lock = threading.Lock()
        self.lines = {}

    def log(self, name, message):
        if name not in NAMES:
            name = "server"
        line = asctime() + " - " + message.rstrip("\n")
        with self.lock:
            self.lines.setdefault(name, deque(maxlen=self.keep)).append(line)
            try:
                with open(os.path.join(self.directory, name + ".log"), "a") as f:
                    f.write(line + "\n")
            except OSError:
                pass
        if self.echo:
            sys.stderr.write(name + ": " + message.rstrip("\n") + "\n")

    def tail(self, name, num_lines=200, skip=0):
        """The last num_lines lines of a log, skipping `skip` from the end,
        oldest first, as one string ending in a newline (or "")."""
        with self.lock:
            lines = list(self.lines.get(name, ()))
        if not lines:
            path = os.path.join(self.directory, name + ".log")
            if os.path.exists(path):
                with open(path) as f:
                    lines = [l.rstrip("\n") for l in f.readlines()[-(num_lines + skip + 1):]]
        end = len(lines) - skip
        chosen = lines[max(0, end - num_lines):max(0, end)]
        return "".join(l + "\n" for l in chosen)

    def for_name(self, name):
        return lambda message: self.log(name, message)
