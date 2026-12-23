"""Tests for the local demonstration HTTP helpers and new demo actions."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib import request

from server import DEMO, DemoState, Handler, clone_platform
from smart_contract_platform import Transaction
from smart_contract_platform.contracts import COUNTER_CODE


def _post(base: str, path: str, payload: dict | None = None) -> tuple[int, dict]:
    raw = json.dumps(payload or {}).encode()
    req = request.Request(
        base + path,
        data=raw,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with request.urlopen(req) as resp:
            return resp.status, json.loads(resp.read().decode())
    except Exception as exc:  # urllib raises HTTPError on 4xx
        if hasattr(exc, "code") and hasattr(exc, "read"):
            return exc.code, json.loads(exc.read().decode())
        raise


class DemoApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.demo = DemoState()

    def test_receipt_includes_hmac_verification(self) -> None:
        alice = self.demo.address_of("alice")
        receipt = self.demo.sign_and_submit(
            Transaction(
                kind="deploy",
                sender=alice,
                nonce=self.demo.platform.accounts.get_nonce(alice),
                payload={"code": COUNTER_CODE},
                value=0,
                gas_limit=100,
            )
        )
        self.assertTrue(receipt["signature_valid"])
        self.assertEqual(receipt["signature_scheme"], "HMAC-SHA256")
        self.assertTrue(receipt["signature_preview"])
        self.assertEqual(receipt["status"], "success")

    def test_determinism_matches_and_leaves_live_ledger(self) -> None:
        self.demo.ensure_counter()
        before = self.demo.platform.snapshot()
        result = self.demo.demo_determinism()
        demo = result["determinism_demo"]
        self.assertTrue(demo["identical"])
        self.assertTrue(demo["live_unchanged"])
        self.assertEqual(demo["run_1"], demo["run_2"])
        self.assertEqual(demo["run_1"]["status"], "success")
        self.assertTrue(demo["run_1"]["signature_valid"])
        self.assertEqual(self.demo.platform.snapshot(), before)
        self.assertIsNotNone(self.demo.find_counter())
        live_counter = self.demo.platform.engine.get_storage(self.demo.find_counter(), "count")
        self.assertEqual(demo["run_1"]["counter"], live_counter + 1)

    def test_tamper_is_detected_and_can_be_restored(self) -> None:
        result = self.demo.demo_tamper()
        demo = result["tamper_demo"]
        self.assertTrue(demo["before_valid"])
        self.assertFalse(demo["after_valid"])
        self.assertTrue(demo["detected"])
        self.assertFalse(result["chain_valid"])
        self.assertTrue(result["chain_tampered"])
        restored = self.demo.restore_chain()
        self.assertTrue(restored["chain_valid"])
        self.assertFalse(restored["chain_tampered"])
        self.assertTrue(restored["tamper_demo"]["restored"])
        self.assertTrue(restored["tamper_demo"]["after_restore_valid"])

    def test_clone_platform_is_independent(self) -> None:
        first = clone_platform(self.demo.platform)
        alice = self.demo.address_of("alice")
        dave = first.create_account("dave", 7)
        live_addresses = {item["address"] for item in self.demo.platform.accounts.list_accounts()}
        self.assertNotIn(dave, live_addresses)
        self.assertEqual(self.demo.platform.accounts.get_balance(alice), 1000)



    def test_save_and_load_restores_accounts_and_keys(self) -> None:
        path = Path(tempfile.mkdtemp()) / "saved_state.json"
        demo = DemoState(save_path=path)
        carol = demo.platform.create_account("carol", 50)
        demo.remember("carol", carol)
        result = demo.save_state()
        self.assertEqual(result["persist_demo"]["action"], "saved")
        self.assertTrue(path.exists())
        data = path.read_text(encoding="utf-8")
        self.assertIn("secrets", data)
        self.assertIn("labels", data)
        demo.seed()
        self.assertFalse(any(item.get("label") == "carol" for item in demo.view()["accounts"]))
        loaded = demo.load_state()
        self.assertEqual(loaded["persist_demo"]["action"], "loaded")
        labels = {item["label"]: item for item in loaded["accounts"]}
        self.assertEqual(labels["carol"]["balance"], 50)
        self.assertEqual(demo.platform.accounts.secret_for_demo(carol), demo.platform.accounts.secret_for_demo(labels["carol"]["address"]))

    def test_load_missing_file_raises(self) -> None:
        demo = DemoState(save_path=Path(tempfile.mkdtemp()) / "missing.json")
        with self.assertRaisesRegex(ValueError, "Saved state file not found"):
            demo.load_state()

    def test_rejection_kinds_leave_state_unchanged(self) -> None:
        expected = {
            "signature": "Invalid signature",
            "nonce": "Invalid nonce",
            "balance": "Insufficient balance",
        }
        for kind, message in expected.items():
            with self.subTest(kind=kind):
                demo = DemoState()
                before = demo.platform.snapshot()
                result = demo.demo_rejection(kind)
                payload = result["rejection_demo"]
                self.assertTrue(payload["rejected"], payload)
                self.assertTrue(payload["unchanged"], payload)
                self.assertEqual(payload["error"], message)
                self.assertEqual(demo.platform.snapshot(), before)
                self.assertFalse(any(
                    item["kind"] == "contract" for item in demo.platform.accounts.list_accounts()
                ))

    def test_event_query_filters_by_name_and_contract(self) -> None:
        from scenarios import build_combined_transfer_scenario
        demo = DemoState()
        platform, ids = build_combined_transfer_scenario()
        demo.platform = platform
        demo.labels = {
            ids["alice"]: "alice",
            ids["bob"]: "bob",
            ids["contract"]: "counter",
            ids["transfer"]: "transfer",
        }
        by_name = demo.query_events(name="CounterChanged")
        self.assertGreaterEqual(by_name["matched"], 1)
        self.assertTrue(all(item["name"] == "CounterChanged" for item in by_name["events"]))
        by_contract = demo.query_events(contract=ids["transfer"])
        self.assertTrue(all(item["contract"] == ids["transfer"] for item in by_contract["events"]))
        empty = demo.query_events(name="DoesNotExist")
        self.assertEqual(empty["matched"], 0)
        self.assertEqual(empty["events"], [])
        self.assertGreater(empty["total"], 0)


class DemoHttpTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self) -> None:
        self._save_dir = tempfile.TemporaryDirectory()
        DEMO.save_path = Path(self._save_dir.name) / "saved_state.json"
        _post(self.base, "/api/reset")

    def tearDown(self) -> None:
        self._save_dir.cleanup()

    def test_page_and_new_endpoints(self) -> None:
        with request.urlopen(self.base + "/") as resp:
            body = resp.read().decode()
            self.assertEqual(resp.status, 200)
        self.assertIn("Локальный учебный прототип: браузер обращается к тому же движку Python.", body)
        self.assertIn("本地教学原型，浏览器调用同一套 Python 引擎。", body)
        self.assertNotIn("Майнинг и консенсус не реализуются", body)
        self.assertNotIn("不实现挖矿和共识", body)

        code, data = _post(self.base, "/api/demo/determinism")
        self.assertEqual(code, 200)
        self.assertTrue(data["determinism_demo"]["identical"])
        self.assertTrue(data["determinism_demo"]["live_unchanged"])

        code, data = _post(self.base, "/api/demo/tamper")
        self.assertEqual(code, 200)
        self.assertTrue(data["tamper_demo"]["detected"])
        self.assertFalse(data["chain_valid"])

        code, data = _post(self.base, "/api/demo/restore-chain")
        self.assertEqual(code, 200)
        self.assertTrue(data["chain_valid"])
        self.assertFalse(data["chain_tampered"])

    def test_save_load_reject_and_event_query_endpoints(self) -> None:
        with request.urlopen(self.base + "/") as resp:
            body = resp.read().decode()
        self.assertIn("Сохранить состояние", body)
        self.assertIn("保存状态", body)
        self.assertIn("Неверная подпись", body)
        self.assertIn("错误签名", body)
        self.assertIn("Отфильтровать", body)
        self.assertIn("显示全部", body)

        code, data = _post(self.base, "/api/accounts", {"public_id": "carol", "balance": 50})
        self.assertEqual(code, 200)
        code, data = _post(self.base, "/api/save")
        self.assertEqual(code, 200)
        self.assertEqual(data["persist_demo"]["action"], "saved")
        _post(self.base, "/api/reset")
        code, data = _post(self.base, "/api/load")
        self.assertEqual(code, 200)
        self.assertTrue(any(item.get("label") == "carol" and item["balance"] == 50 for item in data["accounts"]))

        before = data
        for kind, message in (("signature", "Invalid signature"), ("nonce", "Invalid nonce"), ("balance", "Insufficient balance")):
            code, data = _post(self.base, "/api/demo/reject", {"kind": kind})
            self.assertEqual(code, 200)
            self.assertTrue(data["rejection_demo"]["rejected"])
            self.assertTrue(data["rejection_demo"]["unchanged"])
            self.assertEqual(data["rejection_demo"]["error"], message)

        _post(self.base, "/api/demo/combined")
        with request.urlopen(self.base + "/api/events?name=CounterChanged") as resp:
            payload = json.loads(resp.read().decode())
            self.assertEqual(resp.status, 200)
        self.assertGreaterEqual(payload["matched"], 1)
        self.assertTrue(all(item["name"] == "CounterChanged" for item in payload["events"]))
        with request.urlopen(self.base + "/api/events?name=DoesNotExist") as resp:
            empty = json.loads(resp.read().decode())
        self.assertEqual(empty["matched"], 0)


if __name__ == "__main__":
    unittest.main()
