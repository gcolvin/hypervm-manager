"""
The ethereum driver: a stub with the shape of the real one.

What the real driver did (COMPAT.md 3.5) and what this one needs to do
it: an RPC endpoint (web3), the token contract addresses per network,
and the receipt checks listed in verify_deposit below.  Until those are
configured, every deposit answers "not configured".  Signatures are
EIP-191 (the base class), which needs no chain.  The hot wallet address
derives from signing.pem (COMPAT.md 10.4), so /info already shows the
address a real driver would use.
"""
from . import Driver


class EthereumDriver(Driver):
    name = "ethereum"

    def address(self):
        return self.config["payment_engine"].get("address") or self.keys.hotwallet_address() or ""

    def info(self):
        d = super().info()
        d["network"] = "mainnet" if self.config["network"] == "mainnet" else "sepolia"
        cold = self.config["payment_engine"].get("cold_address_royalty")
        if cold:
            d["cold_address_royalty"] = cold
        return d

    def verify_deposit(self, tx, txid):
        """A real driver: fetch the transaction and its receipt; require
        receipt status 1; require the block time within grace_period;
        require `to` == the currency's token contract and `from` ==
        tx["origin"]; require the call data to be transfer(address,uint256)
        (selector a9059cbb) to this node's hot wallet; the credited value
        is the uint256 argument.  Messages on failure are listed in
        COMPAT.md 3.5."""
        return False, "ethereum driver not configured (no RPC endpoint)", 0, tx["origin"]
