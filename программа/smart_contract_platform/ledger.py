"""Deterministic hash-linked ledger for accepted transaction receipts."""

from dataclasses import dataclass, field
import hashlib
from typing import Any

from .transaction import canonical_json


@dataclass
class Block:
    index: int
    previous_hash: str
    receipts: list[dict[str, Any]] = field(default_factory=list)
    hash: str = ""

    def content(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "previous_hash": self.previous_hash,
            "receipts": self.receipts,
        }

    def calculate_hash(self) -> str:
        return hashlib.sha256(canonical_json(self.content()).encode()).hexdigest()


class Ledger:
    def __init__(self) -> None:
        genesis = Block(index=0, previous_hash="0" * 64)
        genesis.hash = genesis.calculate_hash()
        self.blocks: list[Block] = [genesis]

    def add_block(self, receipts: list[dict[str, Any]]) -> Block:
        block = Block(
            index=len(self.blocks),
            previous_hash=self.blocks[-1].hash,
            receipts=receipts,
        )
        block.hash = block.calculate_hash()
        self.blocks.append(block)
        return block

    def get_chain(self) -> list[dict[str, Any]]:
        return [
            {**block.content(), "hash": block.hash}
            for block in self.blocks
        ]

    def _blocks_from_chain(self, chain_data: list[dict[str, Any]]) -> list[Block]:
        blocks = []
        for item in chain_data:
            blocks.append(
                Block(
                    index=item["index"],
                    previous_hash=item["previous_hash"],
                    receipts=item["receipts"],
                    hash=item["hash"],
                )
            )
        return blocks

    def verify_chain(self) -> bool:
        for index, block in enumerate(self.blocks):
            if block.index != index or block.hash != block.calculate_hash():
                return False
            if index > 0 and block.previous_hash != self.blocks[index - 1].hash:
                return False
        return True
