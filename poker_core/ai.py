from __future__ import annotations

import random
import warnings
from itertools import combinations
from typing import Any

from poker_core.cards import Action, ActionType, Card, full_deck
from poker_core.engine import Observation
from poker_core.evaluator import HandRank, compare_hands, evaluate_hand

DIFFICULTIES: dict[str, dict[str, float]] = {
    "easy": {"call_threshold": 0.08, "raise_threshold": 0.78, "aggression": 0.6, "bluff_freq": 0.02, "randomness": 0.15},
    "normal": {"call_threshold": 0.03, "raise_threshold": 0.67, "aggression": 1.0, "bluff_freq": 0.08, "randomness": 0.08},
    "hard": {"call_threshold": 0.00, "raise_threshold": 0.58, "aggression": 1.4, "bluff_freq": 0.15, "randomness": 0.03},
}


class RuleAI:
    """Reproducible rule-based opponent with no access to hidden state."""

    def __init__(self, rng: random.Random, difficulty: str = "normal") -> None:
        if difficulty not in DIFFICULTIES:
            raise ValueError(f"Unknown difficulty: {difficulty}")
        self.rng = rng
        self.difficulty = difficulty
        self.params = DIFFICULTIES[difficulty]
        self._decision_errors = 0

    def decide(self, observation: Observation) -> Action:
        try:
            action = self._choose_action(observation)
        except Exception:
            self._decision_errors += 1
            if self._decision_errors >= 3:
                warnings.warn("RuleAI 连续 3 次决策异常，强制弃牌", RuntimeWarning, stacklevel=2)
                self._decision_errors = 0
            return self._fallback(observation)
        if not self._is_legal(action, observation):
            return self._fallback(observation)
        return action

    def _fallback(self, observation: Observation) -> Action:
        types = {action.type for action in observation.legal_actions}
        for action_type in (ActionType.CHECK, ActionType.CALL, ActionType.FOLD):
            if action_type in types:
                amount = next((a.amount for a in observation.legal_actions if a.type == action_type), None)
                return Action(observation.player_id, action_type, amount if action_type == ActionType.CALL else None)
        return Action(observation.player_id, ActionType.FOLD)

    def _is_legal(self, action: Action, observation: Observation) -> bool:
        candidates = [a for a in observation.legal_actions if a.type == action.type]
        if not candidates:
            return False
        if action.type in {ActionType.FOLD, ActionType.CHECK}:
            return True
        if action.type == ActionType.CALL:
            return True
        if action.type == ActionType.ALLIN:
            return action.amount is None or action.amount == candidates[0].amount
        if type(action.amount) is not int:
            return False
        maximum = next((a.amount for a in observation.legal_actions if a.type == ActionType.ALLIN), None)
        return candidates[0].amount <= action.amount <= maximum

    def _choose_action(self, observation: Observation) -> Action:
        if observation.street == "PREFLOP":
            return self._preflop_action(observation)
        equity = self._estimate_equity(observation)
        return self._equity_action(observation, equity)

    def _preflop_tier(self, cards: tuple[Card, ...]) -> str:
        if len(cards) != 2:
            raise ValueError("Preflop tier requires two hole cards")
        high, low = sorted((card.rank for card in cards), reverse=True)
        suited = cards[0].suit == cards[1].suit
        pair = high == low
        if pair and high >= 13:
            return "S"
        if high == 14 and low == 13:
            return "S"
        if pair and high in {11, 12}:
            return "A"
        if suited and ((high == 14 and low in {11, 12}) or (high == 13 and low == 12)):
            return "A"
        if pair and high in {9, 10}:
            return "B"
        if not suited and ((high == 14 and low == 11) or (high == 13 and low == 12)):
            return "B"
        if suited and ((high, low) in {(12, 11), (11, 10), (10, 9)}):
            return "B"
        if pair and 6 <= high <= 8:
            return "C"
        if suited and ((high == 14 and 6 <= low <= 9) or (high, low) in {(8, 9), (6, 7)}):
            return "C"
        return "D"

    def _preflop_action(self, observation: Observation) -> Action:
        tier = self._preflop_tier(observation.hole_cards)
        legal = {action.type for action in observation.legal_actions}
        if tier == "S" and ActionType.RAISE in legal:
            return self._sized_raise(observation)
        if tier == "A":
            if ActionType.RAISE in legal and self.rng.random() < 0.65 * self.params["aggression"]:
                return self._sized_raise(observation)
            return self._call_or_check(observation)
        if tier in {"B", "C"} and observation.position == "BTN":
            return self._call_or_check(observation)
        if observation.to_call == 0 and ActionType.CHECK in legal:
            return Action(observation.player_id, ActionType.CHECK)
        if tier == "B" and observation.to_call <= observation.min_bet:
            return self._call_or_check(observation)
        return Action(observation.player_id, ActionType.FOLD)

    def _call_or_check(self, observation: Observation) -> Action:
        legal = {action.type: action for action in observation.legal_actions}
        if observation.to_call > 0 and ActionType.CALL in legal:
            return Action(observation.player_id, ActionType.CALL, legal[ActionType.CALL].amount)
        if ActionType.CHECK in legal:
            return Action(observation.player_id, ActionType.CHECK)
        return Action(observation.player_id, ActionType.FOLD)

    def _estimate_equity(self, observation: Observation) -> float:
        known = {*observation.hole_cards, *observation.board}
        remaining = [card for card in full_deck() if card not in known]
        opponents = observation.active_players - 1
        if opponents <= 0:
            return 1.0
        if observation.street == "RIVER":
            return self._river_equity(observation, remaining, opponents)
        iterations = 500 if observation.street == "FLOP" else 1000
        wins = 0.0
        for _ in range(iterations):
            sampled = self.rng.sample(remaining, opponents * 2 + (5 - len(observation.board)))
            cursor = 0
            opponent_holes: list[list[Card]] = []
            for _ in range(opponents):
                opponent_holes.append(sampled[cursor:cursor + 2])
                cursor += 2
            runout = sampled[cursor:cursor + (5 - len(observation.board))]
            full_board = [*observation.board, *runout]
            opponent_ranks = [evaluate_hand([*full_board, *hole]) for hole in opponent_holes]
            hero = evaluate_hand([*observation.hole_cards, *full_board])
            best_opponent = max(opponent_ranks)
            comparison = compare_hands(hero, best_opponent)
            if comparison > 0:
                wins += 1.0
            elif comparison == 0:
                wins += 1.0 / (opponents + 1)
        return wins / iterations

    def _river_equity(self, observation: Observation, remaining: list[Card], opponents: int) -> float:
        hero = evaluate_hand([*observation.hole_cards, *observation.board])
        opponent_hands = list(combinations(remaining, 2))
        # 预先转成可比较元组键（与 compare_hands 的类别+踢脚顺序语义一致），
        # 避免每对组合调用两次 compare_hands 造成的性能瓶颈。
        hero_key = (hero.category, *hero.tiebreak)
        keys = [(rank.category, *rank.tiebreak) for rank in (evaluate_hand([*observation.board, *hole]) for hole in opponent_hands)]
        if opponents == 1:
            wins = 0.0
            for other in keys:
                if hero_key > other:
                    wins += 1.0
                elif hero_key == other:
                    wins += 0.5
            return wins / len(keys)
        wins = 0.0
        total = 0
        for first in range(len(opponent_hands)):
            first_card, second_card = opponent_hands[first]
            key_first = keys[first]
            for second in range(first + 1, len(opponent_hands)):
                other = opponent_hands[second]
                if first_card in other or second_card in other:
                    continue
                total += 1
                best = key_first if key_first >= keys[second] else keys[second]
                if hero_key > best:
                    wins += 1.0
                elif hero_key == best:
                    wins += 1.0 / 3.0
        return wins / total if total else 0.0

    def _equity_action(self, observation: Observation, equity: float) -> Action:
        noise = self.rng.uniform(-self.params["randomness"], self.params["randomness"])
        adjusted = equity + noise + (0.03 if observation.position == "BTN" else 0.0)
        pot_odds = observation.to_call / (observation.pot_total + observation.to_call) if observation.to_call else 0.0
        legal = {action.type for action in observation.legal_actions}
        should_raise = adjusted >= self.params["raise_threshold"]
        should_bluff = self.rng.random() < self.params["bluff_freq"] and adjusted < pot_odds
        if (should_raise or should_bluff) and observation.to_call == 0 and ActionType.BET in legal:
            return self._sized_raise(observation)
        if (should_raise or should_bluff) and observation.to_call > 0 and ActionType.RAISE in legal:
            return self._sized_raise(observation)
        if observation.to_call > 0:
            if adjusted >= pot_odds + self.params["call_threshold"]:
                return self._call_or_check(observation)
            return Action(observation.player_id, ActionType.FOLD)
        return self._call_or_check(observation)

    def _sized_raise(self, observation: Observation) -> Action:
        legal = {action.type: action for action in observation.legal_actions}
        action_type = ActionType.BET if observation.current_bet == 0 else ActionType.RAISE
        if action_type not in legal:
            return self._call_or_check(observation)
        minimum = legal[action_type].amount
        maximum = legal[ActionType.ALLIN].amount
        fraction = self.rng.choice((0.5, 0.75, 1.0))
        increment = int(observation.pot_total * fraction * self.params["aggression"])
        target = observation.current_bet + increment if action_type == ActionType.RAISE else increment
        target = max(minimum, min(maximum, target))
        if target == maximum:
            return Action(observation.player_id, ActionType.ALLIN, maximum)
        return Action(observation.player_id, action_type, target)


class AlwaysCallBot(RuleAI):
    def _choose_action(self, observation: Observation) -> Action:
        return self._call_or_check(observation)
