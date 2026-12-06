"""
The node's keys and its setup file (COMPAT.md 10.4).

signing.pem   a secp256k1 private key in SEC1 PEM, made by the `ecdsa`
              package.  Generated on first start.  It signs receipts and
              merklizer posts, and the Ethereum hot wallet derives from it.
setup.json    the old node's FileStorage: license_number, share_number,
              and the license message and signature.
"""
import hashlib
import json
import os
import threading

from ecdsa import SECP256k1, SigningKey, VerifyingKey
from ecdsa.util import sigencode_string, sigdecode_string


class Keys:
    def __init__(self, pem_path):
        self.pem_path = pem_path
        if os.path.exists(pem_path):
            with open(pem_path) as f:
                self.pem = f.read()
        else:
            sk = SigningKey.generate(curve=SECP256k1)
            self.pem = sk.to_pem().decode("ascii")
            with open(pem_path, "w") as f:
                f.write(self.pem)
            os.chmod(pem_path, 0o600)
        self.private = SigningKey.from_pem(self.pem)        # hashfunc defaults to sha1
        self.public_hex = self.private.verifying_key.to_string().hex()   # X||Y, 128 hex

    # ---- the old receipt signature (COMPAT.md 10.1): ECDSA, SHA-1, random k -----

    def sign_legacy(self, data):
        """data: bytes.  Returns 128 hex characters, r||s."""
        return self.private.sign(data).hex()

    @staticmethod
    def verify_legacy(public_hex, signature_hex, data):
        vk = VerifyingKey.from_string(bytes.fromhex(public_hex), curve=SECP256k1)
        try:
            return vk.verify(bytes.fromhex(signature_hex), data)   # sha1, as signed
        except Exception:
            return False

    # ---- the new receipt signature (COMPAT.md 15): ECDSA, SHA-256, RFC 6979 ------

    def sign(self, data):
        """Deterministic ECDSA over SHA-256.  Returns 128 hex characters, r||s."""
        return self.private.sign_deterministic(data, hashfunc=hashlib.sha256,
                                               sigencode=sigencode_string).hex()

    @staticmethod
    def verify(public_hex, signature_hex, data):
        vk = VerifyingKey.from_string(bytes.fromhex(public_hex), curve=SECP256k1)
        try:
            return vk.verify(bytes.fromhex(signature_hex), data, hashfunc=hashlib.sha256,
                             sigdecode=sigdecode_string)
        except Exception:
            return False

    # ---- the Ethereum hot wallet (COMPAT.md 10.4) --------------------------------

    def hotwallet_private_key(self):
        """sha256 of the PEM text, as the old node derived it."""
        return hashlib.sha256(self.pem.encode("utf-8")).hexdigest()

    def hotwallet_address(self):
        try:
            from eth_account import Account
        except ImportError:
            return None
        return Account.from_key(bytes.fromhex(self.hotwallet_private_key())).address


class Setup:
    """setup.json: the old FileStorage.  A flat JSON object."""

    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        self.data = {}
        if os.path.exists(path):
            with open(path) as f:
                try:
                    self.data = json.load(f)
                except ValueError:
                    self.data = {}

    def get(self, key, default=None):
        with self.lock:
            return self.data.get(key, default)

    def all(self):
        with self.lock:
            return dict(self.data)

    def set(self, key, value):
        with self.lock:
            self.data[key] = value
            self._write()

    def unset(self, key):
        with self.lock:
            self.data.pop(key, None)
            self._write()

    def _write(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.data, f, indent=2, sort_keys=True)
        os.replace(tmp, self.path)
