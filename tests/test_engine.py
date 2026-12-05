from __future__ import annotations

import random

import pytest

from poker_core.cards import Action, ActionType, full_deck, parse_cards
from poker_core.config import GameConfig
from poker_core.engine import GameEngine
from poker_core.errors import IllegalActionError


def act(game: GameEngine, seat: int, kind: ActionType, amount: int | None = None):
    return game.apply_action(seat, Action(player_id=seat, type=kind, amount=amount))


def call_limp_to_flop(game: GameEngine) -> None:
    act(game, 2, ActionType.CALL)
    act(game, 3, ActionType.CALL)
    act(game, 1, ActionType.CHECK)
    assert game.street.value == "FLOP"


def test_antes_are_dead_money_and_button_blind_is_only_live_preflop_bet(engine: GameEngine) -> None:
    assert engine.pot == 40
    assert engine.current_bet == 10
    assert [p.street_bet for p in engine.players] == [10, 0, 0]
    assert [p.total_invested for p in engine.players] == [20, 10, 10]
    assert engine.to_call(1) == 0
    assert engine.to_call(2) == 10
    assert engine.to_call(3) == 10
    assert engine.current_player == 2


def test_preflop_limp_costs_every_player_twenty_and_button_may_check(engine: GameEngine) -> None:
    call_limp_to_flop(engine)
    assert engine.pot == 60
    assert all(p.total_invested == 20 for p in engine.players)
    assert all(p.street_bet == 0 for p in engine.players)


def test_preflop_example_raise_to_forty_reopens_action(engine: GameEngine) -> None:
    act(engine, 2, ActionType.CALL)
    act(engine, 3, ActionType.CALL)
    act(engine, 1, ActionType.RAISE, 40)
    assert engine.pot == 90
    assert engine.current_bet == 40
    assert engine.to_call(2) == 30
    assert engine.to_call(3) == 30
    assert not engine.players[1].acted_this_round
    assert not engine.players[2].acted_this_round


@pytest.mark.parametrize("target", [20, 40])
def test_preflop_raise_to_targets_are_legal(engine: GameEngine, target: int) -> None:
    act(engine, 2, ActionType.RAISE, target)
    assert engine.current_bet == target


def test_postflop_minimum_bet_and_raise_increment_follow_last_raise(engine: GameEngine) -> None:
    call_limp_to_flop(engine)
    with pytest.raises(IllegalActionError, match="最小 10"):
        act(engine, 2, ActionType.BET, 9)
    act(engine, 2, ActionType.BET, 10)
    act(engine, 3, ActionType.RAISE, 30)
    actions = engine.legal_actions(1)
    minimum_raise = next(a for a in actions if a.type == ActionType.RAISE)
    assert minimum_raise.amount == 50
    act(engine, 1, ActionType.RAISE, 50)
    assert engine.current_bet == 50


def test_large_raise_sets_next_minimum_to_current_plus_last_increment(engine: GameEngine) -> None:
    call_limp_to_flop(engine)
    act(engine, 2, ActionType.BET, 10)
    act(engine, 3, ActionType.RAISE, 60)
    minimum_raise = next(a for a in engine.legal_actions(1) if a.type == ActionType.RAISE)
    assert minimum_raise.amount == 110


def test_raise_resets_acted_flags_except_for_actor_folded_and_allin(engine: GameEngine) -> None:
    act(engine, 2, ActionType.CALL)
    act(engine, 3, ActionType.CALL)
    assert engine.players[1].acted_this_round
    assert engine.players[2].acted_this_round
    act(engine, 1, ActionType.RAISE, 40)
    assert engine.players[0].acted_this_round
    assert not engine.players[1].acted_this_round
    assert not engine.players[2].acted_this_round


def test_fold_to_last_player_settles_without_dealing_board(engine: GameEngine) -> None:
    act(engine, 2, ActionType.FOLD)
    act(engine, 3, ActionType.FOLD)
    assert engine.hand_over
    assert engine.board == []
    assert engine.pot == 0
    assert engine.players[0].stack == 2020
    assert sum(p.stack for p in engine.players) == 6000


def test_allin_players_get_full_runout_without_more_betting() -> None:
    game = GameEngine(GameConfig(player_count=2, starting_stack=30), rng=random.Random(7))
    game.start_hand()
    act(game, 2, ActionType.ALLIN)
    act(game, 1, ActionType.CALL)
    assert game.hand_over
    assert len(game.board) == 5
    assert all(p.stack >= 0 for p in game.players)
    assert sum(p.stack for p in game.players) == 60


def test_uncalled_raise_is_returned_before_early_settlement(engine: GameEngine) -> None:
    act(engine, 2, ActionType.RAISE, 100)
    act(engine, 3, ActionType.FOLD)
    act(engine, 1, ActionType.FOLD)
    assert engine.hand_over
    assert engine.players[1].total_invested == 20
    assert engine.players[1].stack == 2030
    assert any(e["type"] == "UNCALLED_RETURN" for e in engine.events)
    assert sum(p.stack for p in engine.players) == 6000


def test_short_allin_does_not_reopen_raise_for_player_who_already_acted() -> None:
    game = GameEngine(GameConfig(starting_stack=55), rng=random.Random(3))
    game.start_hand()
    act(game, 2, ActionType.RAISE, 40)
    act(game, 3, ActionType.ALLIN, 45)
    act(game, 1, ActionType.CALL)
    assert game.current_player == 2
    assert game.players[1].acted_this_round
    assert not any(a.type == ActionType.RAISE for a in game.legal_actions(2))


def test_short_allin_leaves_raise_open_for_player_who_has_not_acted() -> None:
    game = GameEngine(GameConfig(starting_stack=100), rng=random.Random(3))
    game.start_hand()
    game.players[2].stack = 45
    game.session_initial_chips = sum(p.stack + p.total_invested for p in game.players)
    act(game, 2, ActionType.RAISE, 40)
    act(game, 3, ActionType.ALLIN, 45)
    assert game.current_player == 1
    assert any(a.type == ActionType.RAISE for a in game.legal_actions(1))


def test_cumulative_short_allins_reopen_action_flag() -> None:
    game = GameEngine(GameConfig(starting_stack=200), rng=random.Random(3))
    game.start_hand()
    game.players[2].stack = 50
    game.players[0].stack = 60
    game.session_initial_chips = sum(p.stack + p.total_invested for p in game.players)
    act(game, 2, ActionType.RAISE, 40)
    act(game, 3, ActionType.ALLIN, 50)
    act(game, 1, ActionType.ALLIN, 70)
    assert game.current_player == 2
    assert not game.players[1].acted_this_round


def test_wrong_player_and_negative_chips_are_rejected(engine: GameEngine) -> None:
    with pytest.raises(IllegalActionError):
        act(engine, 1, ActionType.CHECK)
    assert all(p.stack >= 0 for p in engine.players)


def test_zero_button_blind_allows_preflop_checks() -> None:
    game = GameEngine(GameConfig(button_blind=0), rng=random.Random(11))
    game.start_hand()
    assert game.current_bet == 0
    act(game, 2, ActionType.CHECK)
    act(game, 3, ActionType.CHECK)
    act(game, 1, ActionType.CHECK)
    assert game.street.value == "FLOP"
    assert game.pot == 30


def test_chip_conservation_survives_a_complete_hand(engine: GameEngine) -> None:
    call_limp_to_flop(engine)
    act(engine, 2, ActionType.CHECK)
    act(engine, 3, ActionType.CHECK)
    act(engine, 1, ActionType.CHECK)
    act(engine, 2, ActionType.CHECK)
    act(engine, 3, ActionType.CHECK)
    act(engine, 1, ActionType.CHECK)
    act(engine, 2, ActionType.CHECK)
    act(engine, 3, ActionType.CHECK)
    act(engine, 1, ActionType.CHECK)
    assert engine.hand_over
    assert engine.pot == 0
    assert sum(p.stack for p in engine.players) == 6000


def test_ai_bust_is_processed_after_settlement_and_button_skips_empty_seat() -> None:
    prefix = parse_cards("6s 8h Ks 7s 9d Kh Kd Qc Jc 6d 7d")
    order = prefix + [card for card in full_deck() if card not in prefix]
    game = GameEngine(GameConfig(starting_stack=20), rng=random.Random(5), deck_order=order)
    game.start_hand()
    act(game, 2, ActionType.ALLIN)
    act(game, 3, ActionType.FOLD)
    assert game.hand_over
    assert game.players[1].stack == 0
    assert game.players[1].has_left
    assert not game.session_over
    event_types = [event["type"] for event in game.events]
    assert event_types.index("HAND_END") < event_types.index("PLAYER_LEFT")
    game.start_hand()
    assert game.button == 3
    assert sum(event["amount"] for event in game.events if event["type"] == "POST_ANTE") == 20
    assert all(event.get("seat") != 2 for event in game.events)


def test_normal_heads_up_start_keeps_button_blind_and_pot_is_thirty() -> None:
    game = GameEngine(GameConfig(player_count=2), rng=random.Random(8))
    game.start_hand()
    assert game.pot == 30
    assert game.current_bet == 10
    assert game.current_player == 2
