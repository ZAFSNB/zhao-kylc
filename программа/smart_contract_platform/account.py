"""Account management backed by the shared world state."""

import hashlib
from typing import Any

from .state import StateStore


class AccountError(ValueError):
    """Raised when an account operation violates a platform rule."""


class AccountManager:
    def __init__(self, state: StateStore) -> None:
        self.state = state
        self._secrets: dict[str, str] = {}

    @staticmethod
    def _account_key(address: str) -> str:
        return f"account:{address}"

    def create_account(self, public_id: str, initial_balance: int = 0) -> str:
        if initial_balance < 0:
            raise AccountError("Initial balance cannot be negative")
        address = hashlib.sha256(f"address:{public_id}".encode()).hexdigest()[:40]
        if self.state.contains(self._account_key(address)):
            raise AccountError("Account already exists")
        secret = hashlib.sha256(f"secret:{public_id}".encode()).hexdigest()
        self._secrets[address] = secret
        self.state.set(
            self._account_key(address),
            {"balance": initial_balance, "nonce": 0, "kind": "user"},
        )
        return address

    def create_contract_account(self, deployer: str, nonce: int) -> str:
        public_id = f"contract:{deployer}:{nonce}"
        address = hashlib.sha256(f"address:{public_id}".encode()).hexdigest()[:40]
        if self.state.contains(self._account_key(address)):
            raise AccountError("Account already exists")
        self.state.set(
            self._account_key(address),
            {"balance": 0, "nonce": 0, "kind": "contract"},
        )
        return address

    def list_accounts(self) -> list[dict[str, Any]]:
        accounts: list[dict[str, Any]] = []
        for key, value in self.state.as_dict().items():
            if key.startswith("account:"):
                record = {"address": key.split(":", 1)[1], **value}
                accounts.append(record)
        return sorted(accounts, key=lambda item: (item.get("kind", ""), item["address"]))

    def export_secrets(self) -> dict[str, str]:
        return dict(self._secrets)

    def import_secrets(self, secrets: dict[str, str]) -> None:
        self._secrets = dict(secrets)

    def _load(self, address: str) -> dict[str, Any]:
        account = self.state.get(self._account_key(address))
        if account is None:
            raise AccountError("Unknown account")
        return account

    def _save(self, address: str, account: dict[str, Any]) -> None:
        self.state.set(self._account_key(address), account)

    def get_balance(self, address: str) -> int:
        return self._load(address)["balance"]

    def get_nonce(self, address: str) -> int:
        return self._load(address)["nonce"]

    def increment_nonce(self, address: str) -> None:
        account = self._load(address)
        account["nonce"] += 1
        self._save(address, account)

    def transfer(self, sender: str, recipient: str, amount: int) -> None:
        if amount < 0:
            raise AccountError("Transfer amount cannot be negative")
        source = self._load(sender)
        target = self._load(recipient)
        if source["balance"] < amount:
            raise AccountError("Insufficient balance")
        source["balance"] -= amount
        target["balance"] += amount
        self._save(sender, source)
        self._save(recipient, target)

    def secret_for_demo(self, address: str) -> str:
        """Expose the teaching-only HMAC key to the local demo client."""
        try:
            return self._secrets[address]
        except KeyError as exc:
            raise AccountError("No demo key for this account") from exc
