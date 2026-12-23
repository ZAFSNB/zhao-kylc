"""Acceptance tests for the local smart-contract platform prototype."""

import tempfile
import unittest
from pathlib import Path

from scenarios import build_combined_transfer_scenario, build_counter_scenario
from smart_contract_platform import SmartContractPlatform, Transaction
from smart_contract_platform.account import AccountError
from smart_contract_platform.contracts import COUNTER_CODE
from smart_contract_platform.processor import TransactionError
from smart_contract_platform.state import StateStore


class PlatformAcceptanceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.platform, self.ids = build_counter_scenario()
        self.alice = self.ids["alice"]
        self.contract = self.ids["contract"]
        self.secret = self.platform.accounts.secret_for_demo(self.alice)

    def call_tx(self, **overrides) -> Transaction:
        values = {
            "kind": "call",
            "sender": self.alice,
            "nonce": 2,
            "to": self.contract,
            "payload": {"delta": 3},
            "gas_limit": 100,
        }
        values.update(overrides)
        return Transaction(**values).sign(self.secret)

    def test_account_transfer_and_nonce(self) -> None:
        self.assertEqual(self.platform.accounts.get_balance(self.alice), 985)
        self.assertEqual(self.platform.accounts.get_balance(self.contract), 15)
        self.assertEqual(self.platform.accounts.get_nonce(self.alice), 2)

    def test_state_rollback(self) -> None:
        state = StateStore()
        state.set("key", 1)
        snapshot = state.snapshot()
        state.set("key", 2)
        state.revert(snapshot)
        self.assertEqual(state.get("key"), 1)

    def test_deterministic_execution(self) -> None:
        repeated, _ = build_counter_scenario()
        self.assertEqual(self.platform.state.as_dict(), repeated.state.as_dict())
        self.assertEqual(self.platform.ledger.get_chain(), repeated.ledger.get_chain())
        self.assertEqual(self.platform.events.all(), repeated.events.all())

    def test_invalid_signature_rejected(self) -> None:
        tx = self.call_tx()
        tx.signature = "0" * 64
        with self.assertRaisesRegex(TransactionError, "Invalid signature"):
            self.platform.submit(tx)

    def test_invalid_nonce_rejected(self) -> None:
        with self.assertRaisesRegex(TransactionError, "Invalid nonce"):
            self.platform.submit(self.call_tx(nonce=99))

    def test_insufficient_balance_rejected(self) -> None:
        platform = SmartContractPlatform()
        poor = platform.create_account("poor", 5)
        secret = platform.accounts.secret_for_demo(poor)
        tx = Transaction(
            kind="deploy",
            sender=poor,
            nonce=0,
            payload={"code": COUNTER_CODE},
            value=10,
        ).sign(secret)
        with self.assertRaisesRegex(TransactionError, "Insufficient balance"):
            platform.submit(tx)

    def test_out_of_gas_rolls_back(self) -> None:
        before = self.platform.state.snapshot()
        receipt = self.platform.submit(self.call_tx(gas_limit=10))
        self.assertEqual(receipt.status, "failed")
        self.assertEqual(receipt.error, "Out of gas")
        self.assertEqual(self.platform.state.snapshot(), before)
        self.assertEqual(len(self.platform.events.all()), 1)

    def test_failed_contract_is_atomic(self) -> None:
        failing_code = COUNTER_CODE[:-1] + [{"op": "PUSH", "arg": 0}, {"op": "REQUIRE"}]
        deploy = Transaction(
            kind="deploy",
            sender=self.alice,
            nonce=2,
            payload={"code": failing_code},
            gas_limit=100,
        ).sign(self.secret)
        deployed = self.platform.submit(deploy)
        failing_contract = deployed.contract_address
        before = self.platform.state.snapshot()
        receipt = self.platform.submit(
            self.call_tx(nonce=3, to=failing_contract)
        )
        self.assertEqual(receipt.status, "failed")
        self.assertEqual(receipt.error, "Contract requirement failed")
        self.assertEqual(self.platform.state.snapshot(), before)

    def test_chain_integrity_and_tampering(self) -> None:
        self.assertTrue(self.platform.ledger.verify_chain())
        self.platform.ledger.blocks[1].receipts[0]["gas_used"] = 999
        self.assertFalse(self.platform.ledger.verify_chain())

    def test_event_query(self) -> None:
        events = self.platform.events.query(
            contract=self.contract, name="CounterChanged"
        )
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["value"], 5)

    def test_negative_and_duplicate_account_rejected(self) -> None:
        platform = SmartContractPlatform()
        with self.assertRaisesRegex(AccountError, "cannot be negative"):
            platform.create_account("bad", -1)
        platform.create_account("alice", 10)
        with self.assertRaisesRegex(AccountError, "already exists"):
            platform.create_account("alice", 1)

    def test_duplicate_contract_account_rejected(self) -> None:
        platform = SmartContractPlatform()
        deployer = platform.create_account("alice", 100)
        first = platform.accounts.create_contract_account(deployer, 0)
        with self.assertRaisesRegex(AccountError, "already exists"):
            platform.accounts.create_contract_account(deployer, 0)
        self.assertEqual(platform.accounts.get_balance(first), 0)

    def test_unsupported_opcode_rejected_at_deploy(self) -> None:
        platform = SmartContractPlatform()
        alice = platform.create_account("alice", 1000)
        secret = platform.accounts.secret_for_demo(alice)
        tx = Transaction(
            kind="deploy",
            sender=alice,
            nonce=0,
            payload={"code": [{"op": "FOO"}]},
            gas_limit=100,
        ).sign(secret)
        receipt = platform.submit(tx)
        self.assertEqual(receipt.status, "failed")
        self.assertIn("Unsupported opcode", receipt.error or "")
        self.assertEqual(platform.accounts.get_nonce(alice), 0)
        self.assertEqual(len(platform.ledger.blocks), 1)
        self.assertEqual(len(platform.accounts.list_accounts()), 1)

    def test_combined_transfer_balances(self) -> None:
        platform, ids = build_combined_transfer_scenario()
        self.assertEqual(platform.accounts.get_balance(ids["alice"]), 935)
        self.assertEqual(platform.accounts.get_balance(ids["bob"]), 110)
        self.assertEqual(platform.accounts.get_balance(ids["contract"]), 15)
        self.assertEqual(platform.accounts.get_balance(ids["transfer"]), 40)
        self.assertEqual(platform.engine.get_storage(ids["contract"], "count"), 5)

    def test_save_and_load_restores_demo_keys(self) -> None:
        platform, ids = build_counter_scenario()
        alice = ids["alice"]
        secret = platform.accounts.secret_for_demo(alice)
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "state.json")
            platform.save(path)
            restored = SmartContractPlatform()
            restored.load(path)
        self.assertEqual(restored.accounts.secret_for_demo(alice), secret)
        self.assertEqual(restored.accounts.get_balance(alice), 985)
        receipt = restored.submit(
            Transaction(
                kind="call",
                sender=alice,
                nonce=2,
                to=ids["contract"],
                payload={"delta": 1},
                gas_limit=100,
            ).sign(secret)
        )
        self.assertEqual(receipt.status, "success")
        self.assertEqual(restored.engine.get_storage(ids["contract"], "count"), 6)


if __name__ == "__main__":
    unittest.main()
