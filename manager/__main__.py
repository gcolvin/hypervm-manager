"""
Run the node manager.

    python3 -m manager [--config FILE] [--public-only | --admin-only] [--no-loops] [--no-vm]

One process serves both listeners: the public one on node_port and the
admin one on admin_port (COMPAT.md 2).  The old node used three.
"""
import argparse
import signal
import sys
import threading

from . import admin, loops, server, vm
from .node import Node
from .web import Server


def main(argv=None):
    p = argparse.ArgumentParser(prog="manager", description=__doc__.strip().splitlines()[0])
    p.add_argument("--config", default="config.json", help="JSON configuration file")
    p.add_argument("--public-only", action="store_true")
    p.add_argument("--admin-only", action="store_true")
    p.add_argument("--no-loops", action="store_true", help="do not start the background loops")
    p.add_argument("--no-vm", action="store_true", help="do not attach hypervm")
    args = p.parse_args(argv)

    node = Node(args.config)
    if not args.no_vm:
        vm.attach(node)
    servers = []
    if not args.admin_only:
        servers.append(Server(node.config["bind_public"], int(node.config["node_port"]),
                              server.build(node), "server", node.logger.for_name("server")))
    if not args.public_only:
        servers.append(Server(node.config["bind_admin"], int(node.config["admin_port"]),
                              admin.build(node), "admin", node.logger.for_name("admin")))
    for s in servers:
        s.start()
        node.log("%s listener on port %d" % (s.name, s.port))
    if not args.no_loops:
        loops.start(node)

    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *a: stop.set())
    signal.signal(signal.SIGINT, lambda *a: stop.set())
    try:
        while not stop.wait(1.0):
            pass
    finally:
        for s in servers:
            s.stop()
        if node.loops:
            node.loops.stop()
        node.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
