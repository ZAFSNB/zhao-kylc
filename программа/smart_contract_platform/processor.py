"""Transaction validation, atomic execution, and receipt generation."""

import hmac
from typing import Any

from .account import AccountError, AccountManager
from .engine import ContractExecutionError, ExecutionEngine
from .eventlog import EventLog
from .state import StateStore
from .transaction import Receipt, Transaction, canonical_json


class TransactionError(ValueError):
    """Raised when a transaction is invalid before execution."""


class TransactionProcessor:
    DEPLOY_GAS = 20

    def __init__(
        self,
        state: StateStore,
        accounts: AccountManager,
        engine: ExecutionEngine,
        events: EventLog,
    ) -> None:
        self.state = state
        self.accounts = accounts
        self.engine = engine
        self.events = events

    def validate(self, tx: Transaction) -> bool:
        if tx.kind not in {"deploy", "call"}:
            raise TransactionError("Unsupported transaction kind")
        if tx.value < 0 or tx.gas_limit < 0:
            raise TransactionError("Negative value or gas limit")
        if tx.nonce != self.accounts.get_nonce(tx.sender):
            raise TransactionError("Invalid nonce")
        if self.accounts.get_balance(tx.sender) < tx.value:
            raise TransactionError("Insufficient balance")
        if tx.kind == "call":
            if not tx.to:
                raise TransactionError("Missing contract address")
            self.accounts.get_balance(tx.to)
        if "code" not in tx.payload and tx.kind == "deploy":
            raise TransactionError("Missing contract code")

        secret = self.accounts.secret_for_demo(tx.sender)
        expected = hmac.new(
            secret.encode(), canonical_json(tx.signing_payload()).encode(), "sha256"
        ).hexdigest()
        if not hmac.compare_digest(expected, tx.signature):
            raise TransactionError("Invalid signature")
        return True

    def apply(self, tx: Transaction) -> Receipt:
        self.validate(tx)
        state_snapshot = self.state.snapshot()
        event_snapshot = self.events.snapshot()
        gas_used = 0

        try:
            self.accounts.increment_nonce(tx.sender)
            if tx.kind == "deploy":
                contract_address = self.accounts.create_contract_account(
                    tx.sender, tx.nonce
                )
                self.accounts.transfer(tx.sender, contract_address, tx.value)
                self.engine.store_code(contract_address, tx.payload["code"])
                gas_used = self.DEPLOY_GAS
                if gas_used > tx.gas_limit:
                    raise ContractExecutionError("Out of gas", gas_used)
            else:
                contract_address = tx.to
                self.accounts.transfer(tx.sender, contract_address, tx.value)
                result = self.engine.execute(
                    contract_address, tx.payload, tx.gas_limit, tx.tx_id
                )
                gas_used = result.gas_used
            return Receipt(
                tx.tx_id,
                "success",
                gas_used,
                contract_address,
                result.state_changes if tx.kind == "call" else {},
            )
        except (ContractExecutionError, AccountError) as exc:
            self.state.revert(state_snapshot)
            self.events.revert(event_snapshot)
            gas_used = getattr(exc, "gas_used", gas_used)
            return Receipt(
                tx.tx_id,
                "failed",
                gas_used,
                error=str(exc),
            )
