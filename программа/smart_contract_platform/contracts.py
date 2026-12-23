"""Example smart-contract programs for the teaching platform.

Each contract is a list of stack-machine instructions.  The platform executes
only these opcodes, which keeps execution deterministic and bounded.
"""

# Counter contract: reads `count`, adds `delta`, stores it back, emits an event.
COUNTER_CODE = [
    {"op": "SLOAD", "arg": "count"},
    {"op": "LOAD_ARG", "arg": "delta"},
    {"op": "ADD"},
    {"op": "DUP"},
    {"op": "SSTORE", "arg": "count"},
    {"op": "EMIT", "arg": "CounterChanged"},
    {"op": "STOP"},
]

# Transfer contract: moves `amount` from the contract account to `recipient`.
# Gas: LOAD_ARG(2) + LOAD_ARG(2) + TRANSFER(15) + EMIT(3) + STOP(0) = 22.
TRANSFER_CODE = [
    {"op": "LOAD_ARG", "arg": "recipient"},
    {"op": "LOAD_ARG", "arg": "amount"},
    {"op": "TRANSFER"},
    {"op": "EMIT", "arg": "Transferred"},
    {"op": "STOP"},
]
