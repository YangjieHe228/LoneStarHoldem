from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class PlayerActionContext:
    """Snapshot of the human player's situation right before one action."""

    street: str
    position: str
    action_type: str
    amount: int | None
    to_call_before: int
    pot_before: int
    min_bet: int


@dataclass(frozen=True, slots=True)
class SessionContext:
    hands_played: int
    folds: int


def _pot_odds(to_call: int, pot_before: int) -> float:
    if to_call <= 0:
        return 0.0
    return to_call / (pot_before + to_call)


def generate_comment(record: dict[str, Any], actions: list[PlayerActionContext], session: SessionContext) -> str:
    """Return one template-based Chinese coaching line for the finished hand.

    Rules follow the first version agreed in the handoff: position mistake,
    odds mistake, over-folding and sizing anomaly, each with an English term.
    """
    for act in actions:
        if (
            act.street == "PREFLOP"
            and act.action_type == "fold"
            and act.position == "BTN"
            and act.to_call_before <= act.min_bet
        ):
            return "你在按钮位（Button）几乎免费的情况下弃牌（Fold），放弃了位置优势，属于位置失误（Position Mistake）。"
    for act in actions:
        if act.action_type == "call" and act.to_call_before > 0:
            odds = _pot_odds(act.to_call_before, act.pot_before)
            if odds > 0.45:
                return f"你以约 {odds:.0%} 的底池赔率（Pot Odds）跟注（Call），成本明显偏高，属于赔率失误（Odds Mistake）。"
    folded_this_hand = any(act.action_type == "fold" for act in actions)
    if session.hands_played >= 10 and session.folds / session.hands_played > 0.7 and folded_this_hand:
        rate = session.folds / session.hands_played
        return f"近 {session.hands_played} 手你弃牌（Fold）率约 {rate:.0%}，过度弃牌（Over-Folding）会让你漏掉应得的底池权益。"
    for act in actions:
        if (
            act.action_type in {"bet", "raise"}
            and act.amount is not None
            and act.pot_before >= act.min_bet * 4
            and act.amount < act.pot_before * 0.25
        ):
            return f"底池（Pot）{act.pot_before} 时你仅投入 {act.amount}，下注尺度（Sizing）过小给对手免费牌，属于尺度异常（Sizing Anomaly）。"
    return "本手（Hand）无特别可点评之处。"
