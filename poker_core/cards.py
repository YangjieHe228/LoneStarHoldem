from __future__ import annotations

import random
from dataclasses import dataclass
from enum import Enum
from typing import Iterable

RANK_LABELS = {6: "6", 7: "7", 8: "8", 9: "9", 10: "T", 11: "J", 12: "Q", 13: "K", 14: "A"}
RANK_VALUES = {label: rank for rank, label in RANK_LABELS.items()}
SUITS = ("s", "h", "d", "c")


@dataclass(frozen=True, slots=True, order=True)
class Card:
    rank: int
    suit: str

    def __post_init__(self) -> None:
        if self.rank not in RANK_LABELS:
            raise ValueError(f"Short-deck rank must be 6..A, got {self.rank}")
        if self.suit not in SUITS:
            raise ValueError(f"Suit must be one of {SUITS}, got {self.suit!r}")

    def __str__(self) -> str:
        return f"{RANK_LABELS[self.rank]}{self.suit}"

    @classmethod
    def parse(cls, text: str) -> "Card":
        if len(text) != 2:
            raise ValueError(f"Invalid card: {text!r}")
        rank_text = text[0].upper()
        suit = text[1].lower()
        if rank_text not in RANK_VALUES:
            raise ValueError(f"Invalid short-deck rank: {rank_text!r}")
        return cls(RANK_VALUES[rank_text], suit)


class ActionType(str, Enum):
    FOLD = "fold"
    CHECK = "check"
    CALL = "call"
    BET = "bet"
    RAISE = "raise"
    ALLIN = "allin"


@dataclass(frozen=True, slots=True)
class Action:
    player_id: int
    type: ActionType
    amount: int | None = None


def full_deck() -> tuple[Card, ...]:
    return tuple(Card(rank, suit) for suit in SUITS for rank in RANK_LABELS)


def parse_cards(text: str) -> list[Card]:
    return [Card.parse(token) for token in text.split()]


class Deck:
    """A deck whose only randomness comes from the injected generator."""

    def __init__(self, rng: random.Random, cards: Iterable[Card] | None = None) -> None:
        self._cards = list(full_deck() if cards is None else cards)
        if len(self._cards) != 36 or len(set(self._cards)) != 36:
            raise ValueError("Deck must contain the 36 unique short-deck cards")
        if cards is None:
            rng.shuffle(self._cards)

    @property
    def order(self) -> tuple[Card, ...]:
        return tuple(self._cards)

    def deal(self, count: int = 1) -> list[Card]:
        if count < 0 or count > len(self._cards):
            raise ValueError("Not enough cards remaining")
        dealt = self._cards[:count]
        del self._cards[:count]
        return dealt
