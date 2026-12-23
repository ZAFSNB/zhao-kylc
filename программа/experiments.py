"""Experiments for the smart-contract platform prototype.

Run from the `prototype` directory:  python experiments.py
Produces four evidence sets used in the thesis (chapter 4):
  1. determinism across 100 independent runs
  2. gas-limit boundary scan for the counter contract
  3. gas comparison between counter and transfer contracts
  4. tamper detection completeness
"""

import json
import os

from scenarios import build_counter_scenario
from smart_contract_platform import SmartContractPlatform, Transaction
from smart_contract_platform.contracts import COUNTER_CODE, TRANSFER_CODE


def experiment_determinism(runs=100):
    reference = None
    identical = True
    for _ in range(runs):
        p, _ = build_counter_scenario()
        snapshot = (p.state.as_dict(), p.ledger.get_chain(), p.events.all())
        if reference is None:
            reference = snapshot
        elif snapshot != reference:
            identical = False
    return {"runs": runs, "all_identical": identical, "counter": 5}


def experiment_gas_boundary():
    rows = []
    for gl in range(1, 31):
        p = SmartContractPlatform()
        alice = p.create_account("alice", 1000)
        secret = p.accounts.secret_for_demo(alice)
        deploy = Transaction(
            kind="deploy", sender=alice, nonce=0,
            payload={"code": COUNTER_CODE}, value=10, gas_limit=100,
        ).sign(secret)
        contract = p.submit(deploy).contract_address
        call = Transaction(
            kind="call", sender=alice, nonce=1, to=contract,
            payload={"delta": 1}, gas_limit=gl,
        ).sign(secret)
        receipt = p.submit(call)
        rows.append({
            "gas_limit": gl,
            "success": receipt.status == "success",
            "gas_used": receipt.gas_used,
        })
    threshold = next(r["gas_limit"] for r in rows if r["success"])
    return {"rows": rows, "min_success_gas_limit": threshold}


def experiment_contract_gas_comparison():
    # Counter call gas
    p, ids = build_counter_scenario()
    counter_gas = p.ledger.blocks[-1].receipts[0]["gas_used"]

    # Transfer contract gas
    p2 = SmartContractPlatform()
    alice = p2.create_account("alice", 1000)
    bob = p2.create_account("bob", 0)
    secret = p2.accounts.secret_for_demo(alice)
    deploy = Transaction(
        kind="deploy", sender=alice, nonce=0,
        payload={"code": TRANSFER_CODE}, value=50, gas_limit=100,
    ).sign(secret)
    contract = p2.submit(deploy).contract_address
    call = Transaction(
        kind="call", sender=alice, nonce=1, to=contract,
        payload={"recipient": bob, "amount": 10}, gas_limit=100,
    ).sign(secret)
    receipt = p2.submit(call)
    transfer_gas = receipt.gas_used
    bob_after = p2.accounts.get_balance(bob)

    return {
        "counter_call_gas": counter_gas,
        "transfer_call_gas": transfer_gas,
        "bob_balance_after_transfer": bob_after,
        "counter_value": 5,
    }


def experiment_tamper_detection():
    def fresh_chain():
        p, ids = build_counter_scenario()
        return p

    cases = {
        "receipt_gas_changed": lambda p: p.ledger.blocks[1].receipts.__setitem__(
            0, {**p.ledger.blocks[1].receipts[0], "gas_used": 999}
        ),
        "hash_field_changed": lambda p: setattr(p.ledger.blocks[1], "hash", "0" * 64),
        "prev_hash_changed": lambda p: setattr(p.ledger.blocks[2], "previous_hash", "f" * 64),
        "index_changed": lambda p: setattr(p.ledger.blocks[1], "index", 99),
    }
    results = {}
    for name, tamper in cases.items():
        p = fresh_chain()
        before = p.ledger.verify_chain()
        tamper(p)
        after = p.ledger.verify_chain()
        results[name] = {"before": before, "after": after, "detected": (before and not after)}
    return results


def main():
    report = {
        "determinism": experiment_determinism(100),
        "gas_boundary": experiment_gas_boundary(),
        "gas_comparison": experiment_contract_gas_comparison(),
        "tamper_detection": experiment_tamper_detection(),
    }
    out_dir = os.path.join(os.path.dirname(__file__), "results")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "experiments.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print("=" * 60)
    print("确定性：", report["determinism"]["runs"], "次运行全部一致 =",
          report["determinism"]["all_identical"])
    print("gas 边界：最小成功 gas_limit =", report["gas_boundary"]["min_success_gas_limit"])
    print("多合约 gas：计数器 =", report["gas_comparison"]["counter_call_gas"],
          "| 转账 =", report["gas_comparison"]["transfer_call_gas"])
    print("  转账后 bob 余额 =", report["gas_comparison"]["bob_balance_after_transfer"])
    for name, r in report["tamper_detection"].items():
        print(f"  篡改[{name}]: 检测到 =", r["detected"])
    print("结果已写入:", out_path)


if __name__ == "__main__":
    main()
