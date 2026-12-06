# This file is a copy of client/hypervm.py from the hypervm repository
# (github.com/gcolvin/hypervm), taken at commit 176ad17.  hypervm is the
# source; change it there and copy it here.  The node manager needs
# nothing else from hypervm at run time.
"""
hypervm client: ship code to a hypervm server and get the result back.

Standard library only.  Importable, or runnable as a command.

    from hypervm import HyperVM
    vm = HyperVM("/tmp/hypervm.sock")          # or ("127.0.0.1", 6666)
    r = vm.run('print("hi")')
    r.exit, r.stdout, r.stderr, r.timed_out    # 0, "hi\\n", "", False
    r.cpu_limit                                # True if it burned past the CPU budget

    vm.put("tool.py", code)                    # store
    r = vm.get("tool.py", stdin="...")         # run stored code

    for chunk in vm.stream(code, stdin=...):   # raw streaming mode
        ...

Command line:

    python3 hypervm.py [--json] ADDRESS CODE [STDIN]
    python3 hypervm.py ADDRESS -f script.py

See PROTOCOL.md for the wire format this wraps.
"""
import json
import socket
import sys
from dataclasses import dataclass
from typing import Iterator, Optional, Tuple, Union

Address = Union[str, Tuple[str, int]]


@dataclass
class Result:
    exit: int
    signal: int
    timed_out: bool       # killed at the wall-clock limit
    cpu_limit: bool       # killed at the CPU-time limit
    stdout: str
    stderr: str
    truncated: bool

    @property
    def ok(self) -> bool:
        return self.exit == 0 and not self.signal and not self.timed_out and not self.cpu_limit


class HyperVMError(Exception):
    """The server refused the request; .status is the HTTP status line."""
    def __init__(self, status: str):
        super().__init__(status)
        self.status = status


class HyperVM:
    def __init__(self, address: Address, vm: str = "python", timeout: Optional[float] = 60.0):
        """
        address: a Unix socket path, or (host, port) for TCP.
        vm:      the hyper-<vm> executable to run code with.
        timeout: socket timeout in seconds; should exceed the server's -t.
        """
        self.address = address
        self.vm = vm
        self.timeout = timeout

    # ---- public API ----------------------------------------------------------

    def run(self, code: str, stdin: str = "", name: str = "code.py",
            hypercycle: Optional[dict] = None) -> Result:
        """POST code, run it now, return the Result."""
        return self._request("POST", name, code, stdin, hypercycle)

    def put(self, name: str, code: str) -> None:
        """Store code on the server under name, for later get()."""
        self._request("PUT", name, code, "", None)

    def get(self, name: str, stdin: str = "", hypercycle: Optional[dict] = None) -> Result:
        """Run code previously stored with put()."""
        return self._request("GET", name, "", stdin, hypercycle)

    def stream(self, code: str, stdin: Optional[bytes] = None, name: str = "code.py",
               hypercycle: Optional[dict] = None) -> Iterator[bytes]:
        """
        Streaming mode: yields the program's stdout as it arrives.  stdin,
        if given, is sent after the request and the write side closed; for
        interactive use, open the socket yourself (see _connect/_headers).
        """
        s = self._connect()
        try:
            s.sendall(self._headers("POST", name, code, 0, hypercycle, stream=True) + code.encode())
            if stdin is not None:
                s.sendall(stdin)
            s.shutdown(socket.SHUT_WR)
            f = s.makefile("rb")
            status = f.readline().decode().strip()
            if not status.startswith("HTTP/1.1 202"):
                raise HyperVMError(status)
            while True:
                chunk = f.read1(65536) if hasattr(f, "read1") else f.read(65536)
                if not chunk:
                    return
                yield chunk
        finally:
            s.close()

    # ---- wire ----------------------------------------------------------------

    def _connect(self) -> socket.socket:
        if isinstance(self.address, str):
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        else:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(self.timeout)
        try:
            s.connect(self.address)
        except OSError:
            s.close()
            raise
        return s

    def _headers(self, method: str, name: str, code: str, stdin_len: int,
                 hypercycle: Optional[dict], stream: bool = False) -> bytes:
        h = [f"{method} {name} HTTP/1.1",
             f"content-type: application/hyper-{self.vm}",
             f"content-length: {len(code.encode())}"]
        if stdin_len:
            h.append(f"stdin-length: {stdin_len}")
        if stream:
            h.append("accept: text/plain")
        if hypercycle is not None:
            h.append("hypercycle: " + json.dumps(hypercycle, separators=(",", ":")))
        return ("\r\n".join(h) + "\r\n\r\n").encode()

    def _request(self, method: str, name: str, code: str, stdin: str,
                 hypercycle: Optional[dict]) -> Optional[Result]:
        stdin_b = stdin.encode()
        s = self._connect()
        try:
            s.sendall(self._headers(method, name, code, len(stdin_b), hypercycle)
                      + code.encode() + stdin_b)
            s.shutdown(socket.SHUT_WR)
            f = s.makefile("rb")
            status = f.readline().decode().strip()
            if method == "PUT":
                if status.startswith("HTTP/1.1 202"):
                    return None
                raise HyperVMError(status)
            if not status.startswith("HTTP/1.1 200"):
                raise HyperVMError(status)
            length = None
            while True:
                line = f.readline()
                if line in (b"\r\n", b"\n", b""):
                    break
                k, _, v = line.decode().partition(":")
                if k.strip().lower() == "content-length":
                    length = int(v)
            body = f.read(length) if length is not None else f.read()
            d = json.loads(body)
            return Result(d["exit"], d["signal"], d["timed_out"], d.get("cpu_limit", False),
                          d["stdout"], d["stderr"], d["truncated"])
        finally:
            s.close()


# ---- command line -------------------------------------------------------------

def _parse_address(a: str) -> Address:
    if ":" in a and not a.startswith("/"):
        host, _, port = a.rpartition(":")
        return (host, int(port))
    return a


def main(argv) -> int:
    as_json = False
    if argv and argv[0] == "--json":
        as_json = True
        argv = argv[1:]
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    address = _parse_address(argv[0])
    if argv[1] == "-f":
        code = open(argv[2]).read()
        stdin = argv[3] if len(argv) > 3 else ""
    else:
        code = argv[1]
        stdin = argv[2] if len(argv) > 2 else ""
    try:
        r = HyperVM(address).run(code, stdin)
    except HyperVMError as e:
        print(e.status, file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps(r.__dict__))
        return 0
    sys.stdout.write(r.stdout)
    sys.stderr.write(r.stderr)
    if r.timed_out:
        print("[timed out]", file=sys.stderr)
    return 124 if r.timed_out else (128 + r.signal if r.signal else r.exit)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
