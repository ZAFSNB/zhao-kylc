"""A small deterministic stack machine for teaching-only smart contracts."""

from dataclasses import dataclass
from typing import Any

from .eventlog import EventLog
from .state import StateStore


class ContractExecutionError(RuntimeError):
    def __init__(self, message: str, gas_used: int = 0) -> None:
        super().__init__(message)
        self.gas_used = gas_used


@dataclass
class ExecutionResult:
    state_changes: dict[str, Any]
    gas_used: int


class ExecutionEngine:
    OPCODE_GAS = {
        "PUSH": 1,
        "LOAD_ARG": 2,
        "SLOAD": 5,
        "SSTORE": 10,
        "ADD": 2,
        "SUB": 2,
        "DUP": 1,
        "POP": 1,
        "EMIT": 3,
        "REQUIRE": 2,
        "TRANSFER": 15,
        "STOP": 0,
    }

    def __init__(self, state: StateStore, events: EventLog, accounts=None) -> None:
        self.state = state
        self.events = events
        self.accounts = accounts

    @staticmethod
    def _storage_key(contract_address: str, key: str) -> str:
        return f"storage:{contract_address}:{key}"

    @staticmethod
    def _code_key(contract_address: str) -> str:
        return f"code:{contract_address}"

    def store_code(self, contract_address: str, code: list[dict[str, Any]]) -> None:
        self.validate_code(code)
        self.state.set(self._code_key(contract_address), code)

    def get_storage(self, contract_address: str, key: str) -> Any:
        return self.state.get(self._storage_key(contract_address, key), 0)

    def validate_code(self, code: list[dict[str, Any]]) -> None:
        if not isinstance(code, list) or not code:
            raise ContractExecutionError("Contract code must be a non-empty list")
        for instruction in code:
            if not isinstance(instruction, dict) or "op" not in instruction:
                raise ContractExecutionError("Invalid instruction")
            if instruction["op"] not in self.OPCODE_GAS:
                raise ContractExecutionError(f"Unsupported opcode: {instruction['op']}")

    def execute(
        self,
        contract_address: str,
        payload: dict[str, Any],
        gas_limit: int,
        tx_id: str,
    ) -> ExecutionResult:
        code = self.state.get(self._code_key(contract_address))
        if code is None:
            raise ContractExecutionError("Contract code not found")
        self.validate_code(code)

        stack: list[Any] = []
        gas_used = 0
        touched: set[str] = set()

        for instruction in code:
            op = instruction["op"]
            gas_used += self.OPCODE_GAS[op]
            if gas_used > gas_limit:
                raise ContractExecutionError("Out of gas", gas_used)

            try:
                if op == "PUSH":
                    stack.append(instruction.get("arg"))
                elif op == "LOAD_ARG":
                    stack.append(payload[instruction["arg"]])
                elif op == "SLOAD":
                    key = instruction["arg"]
                    stack.append(self.get_storage(contract_address, key))
                elif op == "SSTORE":
                    key = instruction["arg"]
                    value = stack.pop()
                    full_key = self._storage_key(contract_address, key)
                    self.state.set(full_key, value)
                    touched.add(full_key)
                elif op in {"ADD", "SUB"}:
                    right, left = stack.pop(), stack.pop()
                    if not isinstance(left, int) or not isinstance(right, int):
                        raise ContractExecutionError("Arithmetic requires integers", gas_used)
                    stack.append(left + right if op == "ADD" else left - right)
                elif op == "DUP":
                    stack.append(stack[-1])
                elif op == "POP":
                    stack.pop()
                elif op == "EMIT":
                    self.events.emit(
                        {
                            "tx_id": tx_id,
                            "contract": contract_address,
                            "name": instruction["arg"],
                            "value": stack[-1],
                        }
                    )
                elif op == "REQUIRE":
                    if not stack.pop():
                        raise ContractExecutionError("Contract requirement failed", gas_used)
                elif op == "TRANSFER":
                    amount = stack.pop()
                    recipient = stack.pop()
                    if self.accounts is None:
                        raise ContractExecutionError("Transfer is not available", gas_used)
                    if not isinstance(amount, int) or amount < 0:
                        raise ContractExecutionError("Invalid transfer amount", gas_used)
                    try:
                        self.accounts.transfer(contract_address, recipient, amount)
                    except Exception as exc:
                        raise ContractExecutionError(f"Transfer failed: {exc}", gas_used) from exc
                    stack.append(amount)
                elif op == "STOP":
                    break
                if len(stack) > 1024:
                    raise ContractExecutionError("Stack limit exceeded", gas_used)
            except (KeyError, IndexError) as exc:
                raise ContractExecutionError(
                    f"Invalid contract execution at {op}", gas_used
                ) from exc

        changes = {key: self.state.get(key) for key in sorted(touched)}
        return ExecutionResult(state_changes=changes, gas_used=gas_used)
