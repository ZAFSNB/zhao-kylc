"""Reusable demonstration scenarios for the teaching platform.

These helpers are used by the command-line demo, unit tests, experiments,
and the local HTTP interface.  Each call creates its own platform instance.
"""

from smart_contract_platform import SmartContractPlatform, Transaction
from smart_contract_platform.contracts import COUNTER_CODE, TRANSFER_CODE


def build_counter_scenario() -> tuple[SmartContractPlatform, dict[str, str]]:
    """Deploy the counter, call it once with delta=5, and transfer value 10+5."""
    platform = SmartContractPlatform()
    alice = platform.create_account("alice", 1000)
    bob = platform.create_account("bob", 100)
    secret = platform.accounts.secret_for_demo(alice)

    deploy = Transaction(
        kind="deploy",
        sender=alice,
        nonce=0,
        payload={"code": COUNTER_CODE},
        value=10,
        gas_limit=100,
    ).sign(secret)
    deploy_receipt = platform.submit(deploy)
    contract = deploy_receipt.contract_address

    call = Transaction(
        kind="call",
        sender=alice,
        nonce=1,
        to=contract,
        payload={"delta": 5},
        value=5,
        gas_limit=100,
    ).sign(secret)
    call_receipt = platform.submit(call)
    return platform, {
        "alice": alice,
        "bob": bob,
        "contract": contract,
        "deploy_gas": str(deploy_receipt.gas_used),
        "call_gas": str(call_receipt.gas_used),
    }


def build_combined_transfer_scenario() -> tuple[SmartContractPlatform, dict[str, str]]:
    """Counter deploy+call, then transfer-contract deploy+call.

    Expected balances (thesis section 4.3): Alice 935, Bob 110,
    counter contract 15, transfer contract 40.
    """
    platform, ids = build_counter_scenario()
    alice = ids["alice"]
    bob = ids["bob"]
    secret = platform.accounts.secret_for_demo(alice)

    deploy = Transaction(
        kind="deploy",
        sender=alice,
        nonce=2,
        payload={"code": TRANSFER_CODE},
        value=50,
        gas_limit=100,
    ).sign(secret)
    transfer_receipt = platform.submit(deploy)
    transfer_addr = transfer_receipt.contract_address

    call = Transaction(
        kind="call",
        sender=alice,
        nonce=3,
        to=transfer_addr,
        payload={"recipient": bob, "amount": 10},
        gas_limit=100,
    ).sign(secret)
    platform.submit(call)
    ids = dict(ids)
    ids["transfer"] = transfer_addr
    ids["transfer_deploy_gas"] = str(transfer_receipt.gas_used)
    return platform, ids
