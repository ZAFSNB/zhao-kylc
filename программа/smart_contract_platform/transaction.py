"""Transaction data, deterministic identifiers, and teaching-only HMAC tags."""

from dataclasses import asdict, dataclass, field
import hashlib
import hmac
import json
from typing import Any


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


@dataclass
class Transaction:
    kind: str
    sender: str
    nonce: int
    to: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)
    value: int = 0
    gas_limit: int = 100
    signature: str = ""

    def signing_payload(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("signature")
        return data

    def sign(self, secret: str) -> "Transaction":
        message = canonical_json(self.signing_payload()).encode()
        self.signature = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
        return self

    @property
    def tx_id(self) -> str:
        return hashlib.sha256(canonical_json(asdict(self)).encode()).hexdigest()


class Receipt:
    def __init__(
        self,
        tx_id: str,
        status: str,
        gas_used: int,
        contract_address: str | None = None,
        state_changes: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> None:
        self.tx_id = tx_id
        self.status = status
        self.gas_used = gas_used
        self.contract_address = contract_address
        self.state_changes = state_changes or {}
        self.error = error

    def as_dict(self) -> dict[str, Any]:
        return {
            "tx_id": self.tx_id,
            "status": self.status,
            "gas_used": self.gas_used,
            "contract_address": self.contract_address,
            "state_changes": self.state_changes,
            "error": self.error,
        }
