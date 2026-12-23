"""End-to-end demonstration of deployment, calls, rollback, and verification."""

import json

from scenarios import build_combined_transfer_scenario, build_counter_scenario
from smart_contract_platform import Transaction


def main() -> None:
    platform, ids = build_counter_scenario()
    alice, contract = ids["alice"], ids["contract"]
    secret = platform.accounts.secret_for_demo(alice)

    failed = Transaction(
        kind="call",
        sender=alice,
        nonce=2,
        to=contract,
        payload={"delta": 1},
        gas_limit=10,
    ).sign(secret)
    failed_receipt = platform.submit(failed)

    repeat_platform, repeat_ids = build_counter_scenario()
    deterministic = (
        platform.state.as_dict() == repeat_platform.state.as_dict()
        and platform.ledger.get_chain() == repeat_platform.ledger.get_chain()
        and platform.events.all() == repeat_platform.events.all()
    )

    integrity_before = platform.ledger.verify_chain()
    original_gas = platform.ledger.blocks[1].receipts[0]["gas_used"]
    platform.ledger.blocks[1].receipts[0]["gas_used"] = 999
    integrity_after_tampering = platform.ledger.verify_chain()
    platform.ledger.blocks[1].receipts[0]["gas_used"] = original_gas

    combined, combined_ids = build_combined_transfer_scenario()

    report = {
        "addresses": ids,
        "counter": platform.engine.get_storage(contract, "count"),
        "alice_balance": platform.accounts.get_balance(alice),
        "alice_nonce_after_rollback": platform.accounts.get_nonce(alice),
        "failed_transaction": failed_receipt.as_dict(),
        "events": platform.events.query(name="CounterChanged"),
        "chain_blocks": len(platform.ledger.blocks),
        "chain_valid": integrity_before,
        "chain_valid_after_tampering": integrity_after_tampering,
        "independent_runs_identical": deterministic,
        "repeat_counter": repeat_platform.engine.get_storage(
            repeat_ids["contract"], "count"
        ),
        "combined_balances": {
            "alice": combined.accounts.get_balance(combined_ids["alice"]),
            "bob": combined.accounts.get_balance(combined_ids["bob"]),
            "counter": combined.accounts.get_balance(combined_ids["contract"]),
            "transfer": combined.accounts.get_balance(combined_ids["transfer"]),
        },
    }
    print(json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
