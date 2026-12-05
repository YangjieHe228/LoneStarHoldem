from __future__ import annotations

import random

from poker_core.ai import RuleAI
from poker_core.cards import Action, ActionType
from poker_core.config import GameConfig
from poker_core.engine import GameEngine


def test_observation_never_contains_opponent_hole_cards(engine: GameEngine) -> None:
    observation = engine.snapshot(2)
    opponent_cards = {str(card) for p in engine.players if p.seat != 2 for card in p.hole_cards}
    own_cards = {str(card) for card in observation.hole_cards}
    assert own_cards
    assert not (opponent_cards & set(observation.visible_card_strings()))
    assert not hasattr(observation, "players")


def test_rule_ai_returns_a_legal_action_with_injected_seed(engine: GameEngine) -> None:
    ai = RuleAI(random.Random(42), difficulty="normal")
    observation = engine.snapshot(engine.current_player)
    action = ai.decide(observation)
    legal = engine.legal_actions(engine.current_player)
    assert any(a.type == action.type for a in legal)


def test_same_seed_and_observation_produce_same_ai_decision(engine: GameEngine) -> None:
    observation = engine.snapshot(2)
    first = RuleAI(random.Random(99)).decide(observation)
    second = RuleAI(random.Random(99)).decide(observation)
    assert first == second


def test_illegal_ai_action_falls_back_without_interrupting_hand(engine: GameEngine) -> None:
    class BadAI(RuleAI):
        def _choose_action(self, observation):
            return Action(player_id=observation.player_id, type=ActionType.BET, amount=999999)

    ai = BadAI(random.Random(1))
    observation = engine.snapshot(2)
    action = ai.decide(observation)
    assert action.type in {ActionType.CALL, ActionType.CHECK, ActionType.FOLD}
    engine.apply_action(2, action)
    assert not engine.hand_over
