from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class GameConfig:
    ante: int = 10
    button_blind: int = 10
    starting_stack: int = 2000
    player_count: int = 3
    ai_difficulty: str = "normal"
    bust_policy: str = "ai_leaves"
    show_comment: bool = True

    @property
    def min_bet_postflop(self) -> int:
        return self.ante

    def validate(self) -> None:
        if not isinstance(self.ante, int) or self.ante <= 0:
            raise ValueError("ante 必须为正整数")
        if not isinstance(self.button_blind, int) or self.button_blind < 0:
            raise ValueError("button_blind 必须为非负整数")
        if not isinstance(self.starting_stack, int) or self.starting_stack < self.ante + self.button_blind:
            raise ValueError("starting_stack 必须至少等于 ante + button_blind")
        if self.player_count not in {2, 3}:
            raise ValueError("player_count 仅支持 2 或 3")
        if self.ai_difficulty not in {"easy", "normal", "hard"}:
            raise ValueError("ai_difficulty 仅支持 easy / normal / hard")
        if self.bust_policy != "ai_leaves":
            raise ValueError("MVP 仅支持 bust_policy = ai_leaves")

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["min_bet_postflop"] = self.min_bet_postflop
        data["deck"] = "shortdeck_36"
        return data
