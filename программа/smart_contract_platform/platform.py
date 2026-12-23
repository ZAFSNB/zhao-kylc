"""Composition root for the six platform components."""

import json

from .account import AccountManager
from .engine import ExecutionEngine
from .eventlog import EventLog
from .ledger import Ledger
from .processor import TransactionProcessor
from .state import StateStore
from .transaction import Receipt, Transaction


class SmartContractPlatform:
    def __init__(self) -> None:
        self.state = StateStore()
        self.events = EventLog()
        self.accounts = AccountManager(self.state)
        self.engine = ExecutionEngine(self.state, self.events, self.accounts)
        self.processor = TransactionProcessor(
            self.state, self.accounts, self.engine, self.events
        )
        self.ledger = Ledger()

    def create_account(self, public_id: str, initial_balance: int = 0) -> str:
        return self.accounts.create_account(public_id, initial_balance)

    def submit(self, tx: Transaction) -> Receipt:
        receipt = self.processor.apply(tx)
        if receipt.status == "success":
            self.ledger.add_block([receipt.as_dict()])
        return receipt

    def snapshot(self) -> dict:
        return {
            "state": self.state.as_dict(),
            "events": self.events.all(),
            "chain": self.ledger.get_chain(),
            "secrets": self.accounts.export_secrets(),
        }

    def save(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.snapshot(), f, ensure_ascii=False, indent=2)

    def load(self, path: str) -> None:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        self.state._data = data["state"]
        self.events._events = data["events"]
        self.ledger.blocks = self.ledger._blocks_from_chain(data["chain"])
        self.accounts.import_secrets(data.get("secrets", {}))

