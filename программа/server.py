"""Local HTTP demonstration UI for the Python smart-contract platform.

The page talks only to this process.  The ledger, virtual machine and
signatures stay in the existing Python package.  There is no mining.
"""

from __future__ import annotations

import argparse
import copy
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from scenarios import build_combined_transfer_scenario, build_counter_scenario
from smart_contract_platform import SmartContractPlatform, Transaction
from smart_contract_platform.account import AccountError
from smart_contract_platform.contracts import COUNTER_CODE, TRANSFER_CODE
from smart_contract_platform.engine import ExecutionEngine
from smart_contract_platform.processor import TransactionError

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
CONTRACTS = {"counter": COUNTER_CODE, "transfer": TRANSFER_CODE}
DEFAULT_SAVE_PATH = ROOT / "results" / "saved_state.json"


def clone_platform(platform: SmartContractPlatform) -> SmartContractPlatform:
    """Build an independent platform with the same state, chain, events and keys."""
    data = platform.snapshot()
    clone = SmartContractPlatform()
    clone.state._data = copy.deepcopy(data["state"])
    clone.events._events = copy.deepcopy(data["events"])
    clone.ledger.blocks = clone.ledger._blocks_from_chain(copy.deepcopy(data["chain"]))
    clone.accounts.import_secrets(copy.deepcopy(data.get("secrets", {})))
    return clone


def annotate_receipt(receipt: dict[str, Any], signature: str, valid: bool = True) -> dict[str, Any]:
    payload = dict(receipt)
    payload["signature_valid"] = valid
    payload["signature_preview"] = (signature[:16] + "…") if signature else ""
    payload["signature_scheme"] = "HMAC-SHA256"
    return payload


class DemoState:
    def __init__(self, save_path: str | Path | None = None) -> None:
        self.save_path = Path(save_path) if save_path else DEFAULT_SAVE_PATH
        self.platform = SmartContractPlatform()
        self.labels: dict[str, str] = {}
        self.last_receipt: dict[str, Any] | None = None
        self.last_demo: dict[str, Any] | None = None
        self.determinism_demo: dict[str, Any] | None = None
        self.tamper_demo: dict[str, Any] | None = None
        self.rejection_demo: dict[str, Any] | None = None
        self.persist_demo: dict[str, Any] | None = None
        self._tamper_backup: dict[str, Any] | None = None
        self.seed()

    def seed(self) -> None:
        self.platform = SmartContractPlatform()
        self.labels = {}
        self.last_receipt = None
        self.last_demo = None
        self.determinism_demo = None
        self.tamper_demo = None
        self.rejection_demo = None
        self.persist_demo = None
        self._tamper_backup = None
        for public_id, balance in (("alice", 1000), ("bob", 100)):
            address = self.platform.create_account(public_id, balance)
            self.labels[address] = public_id

    def remember(self, public_id: str, address: str) -> None:
        self.labels[address] = public_id

    def address_of(self, token: str) -> str:
        token = (token or "").strip()
        if token in self.labels:
            return token
        for address, label in self.labels.items():
            if label == token:
                return address
        if any(
            item["address"] == token
            for item in self.platform.accounts.list_accounts()
        ):
            return token
        raise AccountError(f"Unknown account: {token}")

    def restore_chain_if_needed(self) -> bool:
        if not self._tamper_backup:
            return False
        backup = self._tamper_backup
        block = self.platform.ledger.blocks[backup["index"]]
        block.receipts[0][backup["field"]] = backup["original"]
        self._tamper_backup = None
        if self.tamper_demo is not None:
            self.tamper_demo["restored"] = True
            self.tamper_demo["after_restore_valid"] = self.platform.ledger.verify_chain()
        return True

    def sign_and_submit(self, tx: Transaction, platform: SmartContractPlatform | None = None) -> dict[str, Any]:
        target = platform or self.platform
        secret = target.accounts.secret_for_demo(tx.sender)
        receipt = target.submit(tx.sign(secret))
        payload = annotate_receipt(receipt.as_dict(), tx.signature, valid=True)
        if platform is None:
            self.last_receipt = payload
        return payload

    def find_counter(self) -> str | None:
        for item in self.platform.accounts.list_accounts():
            if item["kind"] == "contract" and self.labels.get(item["address"]) == "counter":
                return item["address"]
        for item in self.platform.accounts.list_accounts():
            if item["kind"] == "contract":
                return item["address"]
        return None

    def ensure_counter(self) -> str:
        existing = self.find_counter()
        if existing:
            return existing
        platform, ids = build_counter_scenario()
        self.platform = platform
        self.labels = {
            ids["alice"]: "alice",
            ids["bob"]: "bob",
            ids["contract"]: "counter",
        }
        self.last_receipt = None
        return ids["contract"]

    def summarize_run(self, platform: SmartContractPlatform, receipt: dict[str, Any], contract: str, alice: str) -> dict[str, Any]:
        return {
            "status": receipt.get("status"),
            "gas_used": receipt.get("gas_used"),
            "signature_valid": receipt.get("signature_valid"),
            "signature_preview": receipt.get("signature_preview"),
            "counter": platform.engine.get_storage(contract, "count"),
            "alice_nonce": platform.accounts.get_nonce(alice),
            "alice_balance": platform.accounts.get_balance(alice),
            "events": len(platform.events.all()),
            "blocks": len(platform.ledger.blocks),
        }

    def demo_determinism(self) -> dict[str, Any]:
        self.restore_chain_if_needed()
        contract = self.ensure_counter()
        alice = self.address_of("alice")
        snapshot = self.platform.snapshot()
        call = {
            "kind": "call",
            "sender": alice,
            "nonce": self.platform.accounts.get_nonce(alice),
            "to": contract,
            "payload": {"delta": 1},
            "value": 0,
            "gas_limit": 100,
        }
        first = clone_platform(self.platform)
        receipt1 = self.sign_and_submit(Transaction(**call), platform=first)
        second = clone_platform(self.platform)
        receipt2 = self.sign_and_submit(Transaction(**call), platform=second)
        run1 = self.summarize_run(first, receipt1, contract, alice)
        run2 = self.summarize_run(second, receipt2, contract, alice)
        live_after = self.platform.snapshot()
        self.determinism_demo = {
            "identical": run1 == run2 and first.state.as_dict() == second.state.as_dict(),
            "live_unchanged": live_after == snapshot,
            "run_1": run1,
            "run_2": run2,
        }
        self.last_demo = None
        self.tamper_demo = None
        self.rejection_demo = None
        self.persist_demo = None
        return {**self.view(), "determinism_demo": self.determinism_demo}

    def demo_tamper(self) -> dict[str, Any]:
        self.restore_chain_if_needed()
        if len(self.platform.ledger.blocks) < 2:
            self.ensure_counter()
        block = self.platform.ledger.blocks[1]
        original = block.receipts[0]["gas_used"]
        before_valid = self.platform.ledger.verify_chain()
        block.receipts[0]["gas_used"] = 999
        self._tamper_backup = {"index": 1, "field": "gas_used", "original": original}
        after_valid = self.platform.ledger.verify_chain()
        self.tamper_demo = {
            "block_index": 1,
            "field": "gas_used",
            "original": original,
            "tampered": 999,
            "before_valid": before_valid,
            "after_valid": after_valid,
            "detected": before_valid and not after_valid,
            "restored": False,
        }
        self.last_demo = None
        self.determinism_demo = None
        self.rejection_demo = None
        self.persist_demo = None
        return {**self.view(), "tamper_demo": self.tamper_demo}

    def restore_chain(self) -> dict[str, Any]:
        if not self._tamper_backup:
            raise ValueError("Chain is not tampered")
        self.restore_chain_if_needed()
        return {**self.view(), "tamper_demo": self.tamper_demo}

    def _ledger_marks(self) -> dict[str, Any]:
        accounts = {
            item["address"]: item
            for item in self.platform.accounts.list_accounts()
        }
        return {
            "account_count": len(accounts),
            "balances": {address: item["balance"] for address, item in accounts.items()},
            "nonces": {address: item["nonce"] for address, item in accounts.items()},
            "events": len(self.platform.events.all()),
            "blocks": len(self.platform.ledger.blocks),
        }

    def clear_transient_demos(self) -> None:
        self.last_demo = None
        self.determinism_demo = None
        self.tamper_demo = None
        self.rejection_demo = None
        self.persist_demo = None

    def save_state(self) -> dict[str, Any]:
        self.restore_chain_if_needed()
        self.save_path.parent.mkdir(parents=True, exist_ok=True)
        self.platform.save(str(self.save_path))
        with self.save_path.open(encoding="utf-8") as handle:
            data = json.load(handle)
        data["labels"] = self.labels
        with self.save_path.open("w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
        self.clear_transient_demos()
        self.persist_demo = {
            "action": "saved",
            "path": "results/saved_state.json",
        }
        return {**self.view(), "persist_demo": self.persist_demo}

    def load_state(self) -> dict[str, Any]:
        if not self.save_path.exists():
            raise ValueError("Saved state file not found")
        restored = SmartContractPlatform()
        restored.load(str(self.save_path))
        with self.save_path.open(encoding="utf-8") as handle:
            data = json.load(handle)
        self.platform = restored
        self.labels = dict(data.get("labels") or {})
        self.last_receipt = None
        self._tamper_backup = None
        self.clear_transient_demos()
        self.persist_demo = {
            "action": "loaded",
            "path": "results/saved_state.json",
        }
        return {**self.view(), "persist_demo": self.persist_demo}

    def query_events(self, name: str = "", contract: str = "") -> dict[str, Any]:
        name = (name or "").strip()
        contract = (contract or "").strip()
        filters: dict[str, Any] = {}
        if name:
            filters["name"] = name
        if contract:
            filters["contract"] = contract
        if filters:
            events = self.platform.events.query(**filters)
        else:
            events = self.platform.events.all()
        return {
            "events": events,
            "filters": {"name": name, "contract": contract},
            "total": len(self.platform.events.all()),
            "matched": len(events),
        }

    def demo_rejection(self, kind: str) -> dict[str, Any]:
        kind = (kind or "").strip()
        if kind not in {"signature", "nonce", "balance"}:
            raise ValueError("Unknown rejection kind")
        self.restore_chain_if_needed()
        prepared = False
        users = [item for item in self.platform.accounts.list_accounts() if item["kind"] == "user"]
        if not users:
            self.seed()
            prepared = True
        sender = self.address_of("alice") if any(
            self.labels.get(item["address"]) == "alice"
            or item["address"] == "alice"
            for item in self.platform.accounts.list_accounts()
        ) else self.platform.accounts.list_accounts()[0]["address"]
        secret = self.platform.accounts.secret_for_demo(sender)
        nonce = self.platform.accounts.get_nonce(sender)
        balance = self.platform.accounts.get_balance(sender)
        if kind == "signature":
            tx = Transaction(
                kind="deploy",
                sender=sender,
                nonce=nonce,
                payload={"code": COUNTER_CODE},
                gas_limit=100,
            ).sign(secret)
            tx.signature = "0" * 64
        elif kind == "nonce":
            tx = Transaction(
                kind="deploy",
                sender=sender,
                nonce=nonce + 99,
                payload={"code": COUNTER_CODE},
                gas_limit=100,
            ).sign(secret)
        else:
            tx = Transaction(
                kind="deploy",
                sender=sender,
                nonce=nonce,
                payload={"code": COUNTER_CODE},
                value=balance + 1,
                gas_limit=100,
            ).sign(secret)
        before = self._ledger_marks()
        error = None
        rejected = False
        try:
            self.platform.submit(tx)
        except TransactionError as exc:
            rejected = True
            error = str(exc)
        after = self._ledger_marks()
        self.clear_transient_demos()
        self.last_receipt = None
        expected = {
            "signature": "Invalid signature",
            "nonce": "Invalid nonce",
            "balance": "Insufficient balance",
        }[kind]
        self.rejection_demo = {
            "kind": kind,
            "error": error,
            "expected": expected,
            "rejected": rejected and error == expected,
            "unchanged": before == after,
            "prepared": prepared,
            "before": before,
            "after": after,
            "signature_valid": kind != "signature",
        }
        return {**self.view(), "rejection_demo": self.rejection_demo}

    def view(self) -> dict[str, Any]:
        accounts = []
        for item in self.platform.accounts.list_accounts():
            item = dict(item)
            item["label"] = self.labels.get(item["address"], "")
            accounts.append(item)
        contracts = []
        state = self.platform.state.as_dict()
        for key, code in state.items():
            if not key.startswith("code:"):
                continue
            address = key.split(":", 1)[1]
            storage = {
                field.split(":", 2)[2]: value
                for field, value in state.items()
                if field.startswith(f"storage:{address}:")
            }
            contracts.append({"address": address, "code": code, "storage": storage})
        return {
            "accounts": accounts,
            "contracts": contracts,
            "chain": self.platform.ledger.get_chain(),
            "chain_valid": self.platform.ledger.verify_chain(),
            "events": self.platform.events.all(),
            "last_receipt": self.last_receipt,
            "rollback_demo": self.last_demo,
            "determinism_demo": self.determinism_demo,
            "tamper_demo": self.tamper_demo,
            "rejection_demo": self.rejection_demo,
            "persist_demo": self.persist_demo,
            "chain_tampered": bool(self._tamper_backup),
            "event_names": sorted(
                {
                    str(event.get("name"))
                    for event in self.platform.events.all()
                    if event.get("name")
                }
            ),
        }


DEMO = DemoState()


def _json(handler: BaseHTTPRequestHandler, code: int, payload: Any) -> None:
    body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


def _read_json(handler: BaseHTTPRequestHandler) -> dict[str, Any]:
    length = int(handler.headers.get("Content-Length", "0") or 0)
    raw = handler.rfile.read(length) if length else b"{}"
    if not raw:
        return {}
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("JSON object expected")
    return data


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path in {"/", "/index.html"}:
            page = (WEB / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(page)
            return
        if path == "/api/state":
            _json(self, 200, DEMO.view())
            return
        if path == "/api/opcodes":
            _json(self, 200, ExecutionEngine.OPCODE_GAS)
            return
        if path == "/api/events":
            query = parse_qs(urlparse(self.path).query)
            name = (query.get("name") or [""])[0]
            contract = (query.get("contract") or [""])[0]
            _json(self, 200, DEMO.query_events(name=name, contract=contract))
            return
        _json(self, 404, {"error": "Not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        try:
            data = _read_json(self)
            if path == "/api/reset":
                DEMO.seed()
                _json(self, 200, DEMO.view())
                return
            if path == "/api/accounts":
                DEMO.restore_chain_if_needed()
                public_id = str(data.get("public_id") or "").strip()
                balance = int(data.get("balance", 0))
                if not public_id:
                    raise ValueError("public_id is required")
                address = DEMO.platform.create_account(public_id, balance)
                DEMO.remember(public_id, address)
                _json(self, 200, {"address": address, **DEMO.view()})
                return
            if path == "/api/deploy":
                DEMO.restore_chain_if_needed()
                sender = DEMO.address_of(str(data.get("sender") or ""))
                name = str(data.get("contract") or "counter")
                if name not in CONTRACTS:
                    raise ValueError("Unknown contract template")
                tx = Transaction(
                    kind="deploy",
                    sender=sender,
                    nonce=DEMO.platform.accounts.get_nonce(sender),
                    payload={"code": CONTRACTS[name]},
                    value=int(data.get("value", 0)),
                    gas_limit=int(data.get("gas_limit", 100)),
                )
                receipt = DEMO.sign_and_submit(tx)
                if receipt.get("contract_address") and name:
                    DEMO.remember(name, receipt["contract_address"])
                _json(self, 200, {"receipt": receipt, **DEMO.view()})
                return
            if path == "/api/call":
                DEMO.restore_chain_if_needed()
                sender = DEMO.address_of(str(data.get("sender") or ""))
                to = DEMO.address_of(str(data.get("to") or ""))
                payload = data.get("payload") or {}
                if not isinstance(payload, dict):
                    raise ValueError("payload must be an object")
                tx = Transaction(
                    kind="call",
                    sender=sender,
                    nonce=DEMO.platform.accounts.get_nonce(sender),
                    to=to,
                    payload=payload,
                    value=int(data.get("value", 0)),
                    gas_limit=int(data.get("gas_limit", 100)),
                )
                receipt = DEMO.sign_and_submit(tx)
                _json(self, 200, {"receipt": receipt, **DEMO.view()})
                return
            if path == "/api/demo/combined":
                DEMO.restore_chain_if_needed()
                platform, ids = build_combined_transfer_scenario()
                DEMO.platform = platform
                DEMO.labels = {
                    ids["alice"]: "alice",
                    ids["bob"]: "bob",
                    ids["contract"]: "counter",
                    ids["transfer"]: "transfer",
                }
                DEMO.last_receipt = None
                DEMO.last_demo = None
                DEMO.determinism_demo = None
                DEMO.tamper_demo = None
                DEMO.rejection_demo = None
                DEMO.persist_demo = None
                DEMO._tamper_backup = None
                _json(self, 200, DEMO.view())
                return
            if path == "/api/demo/rollback":
                DEMO.restore_chain_if_needed()
                contract = DEMO.ensure_counter()
                alice = DEMO.address_of("alice")
                before = {
                    "alice_balance": DEMO.platform.accounts.get_balance(alice),
                    "alice_nonce": DEMO.platform.accounts.get_nonce(alice),
                    "counter": DEMO.platform.engine.get_storage(contract, "count"),
                    "events": len(DEMO.platform.events.all()),
                }
                receipt = DEMO.sign_and_submit(
                    Transaction(
                        kind="call",
                        sender=alice,
                        nonce=DEMO.platform.accounts.get_nonce(alice),
                        to=contract,
                        payload={"delta": 1},
                        gas_limit=10,
                    )
                )
                after = {
                    "alice_balance": DEMO.platform.accounts.get_balance(alice),
                    "alice_nonce": DEMO.platform.accounts.get_nonce(alice),
                    "counter": DEMO.platform.engine.get_storage(contract, "count"),
                    "events": len(DEMO.platform.events.all()),
                }
                DEMO.last_demo = {
                    "receipt": receipt,
                    "before": before,
                    "after": after,
                    "unchanged": before == after,
                }
                DEMO.determinism_demo = None
                DEMO.tamper_demo = None
                DEMO.rejection_demo = None
                DEMO.persist_demo = None
                _json(self, 200, {**DEMO.view(), **DEMO.last_demo})
                return
            if path == "/api/demo/determinism":
                _json(self, 200, DEMO.demo_determinism())
                return
            if path == "/api/demo/tamper":
                _json(self, 200, DEMO.demo_tamper())
                return
            if path == "/api/demo/restore-chain":
                _json(self, 200, DEMO.restore_chain())
                return
            if path == "/api/save":
                DEMO.restore_chain_if_needed()
                _json(self, 200, DEMO.save_state())
                return
            if path == "/api/load":
                _json(self, 200, DEMO.load_state())
                return
            if path == "/api/demo/reject":
                kind = str(data.get("kind") or "")
                _json(self, 200, DEMO.demo_rejection(kind))
                return
            _json(self, 404, {"error": "Not found"})
        except (AccountError, TransactionError, ValueError, json.JSONDecodeError) as exc:
            extra: dict[str, Any] = {}
            if "Invalid signature" in str(exc):
                extra["signature_valid"] = False
                extra["signature_scheme"] = "HMAC-SHA256"
            _json(self, 400, {"error": str(exc), **extra, **DEMO.view()})


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Local demo UI for the smart-contract platform"
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Демонстрационный интерфейс: http://{args.host}:{args.port}/", flush=True)
    print("Локальный учебный прототип: браузер обращается к тому же движку Python.", flush=True)
    print("Остановка: Ctrl+C", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nОстановлено.")
        server.server_close()


if __name__ == "__main__":
    main()
