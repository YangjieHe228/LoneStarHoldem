from __future__ import annotations

import json
import random
import warnings
from pathlib import Path

import pytest

from poker_core.cards import Action, ActionType
from poker_core.config import GameConfig
from poker_core.engine import GameEngine
from poker_core.errors import GameStateError
from poker_core.log import ActionLogger, replay_hand


def _folded_hand(seed: int = 7, player_count: int = 2) -> dict:
    engine = GameEngine(GameConfig(player_count=player_count), rng=random.Random(seed))
    engine.start_hand()
    seat = engine.current_player
    assert seat is not None
    engine.apply_action(seat, Action(seat, ActionType.FOLD))
    assert engine.hand_over
    assert engine.last_hand_record is not None
    return engine.last_hand_record


def _allin_hand(seed: int = 11, player_count: int = 3) -> dict:
    engine = GameEngine(GameConfig(player_count=player_count), rng=random.Random(seed))
    engine.start_hand()
    while not engine.hand_over:
        seat = engine.current_player
        if seat is None:
            break
        actions = engine.legal_actions(seat)
        action = next(a for a in actions if a.type == ActionType.ALLIN)
        engine.apply_action(seat, action)
    assert engine.last_hand_record is not None
    return engine.last_hand_record


def _bet_then_fold_hand(seed: int = 5, player_count: int = 2) -> dict:
    engine = GameEngine(GameConfig(player_count=player_count), rng=random.Random(seed))
    engine.start_hand()
    seat = engine.current_player
    assert seat is not None
    engine.apply_action(seat, Action(seat, ActionType.CALL))
    button = engine.current_player
    assert button is not None and button != seat
    assert engine.to_call(button) == 0
    engine.apply_action(button, Action(button, ActionType.RAISE, 40))
    engine.apply_action(seat, Action(seat, ActionType.FOLD))
    assert engine.hand_over
    assert engine.last_hand_record is not None
    return engine.last_hand_record


def _write_and_load(tmp_path: Path, record: dict) -> dict:
    logger = ActionLogger(tmp_path, GameConfig(player_count=2), seed=7, player_names=["You", "AI-Tight"])
    logger.write_hand(record)
    assert not logger.write_failed
    lines = (tmp_path / logger.session_id / "hands.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    return json.loads(lines[0])


def test_write_hand_fills_session_fields_and_round_trips(tmp_path: Path) -> None:
    record = _folded_hand()
    loaded = _write_and_load(tmp_path, record)
    assert loaded["session_id"].startswith("session_") and loaded["session_id"].endswith("seed7")
    assert loaded["seed"] == 7
    assert loaded["hand_seed"] == 7
    assert loaded["schema_version"] == "1.0"
    assert "deck_order" in loaded and len(loaded["deck_order"]) == 36


def test_replay_folded_hand(tmp_path: Path) -> None:
    record = _write_and_load(tmp_path, _folded_hand())
    engine = replay_hand(record)
    for entry in record["players"]:
        assert engine.players[entry["seat"] - 1].stack == entry["stack_after"]


def test_replay_allin_runout_with_side_pots(tmp_path: Path) -> None:
    record = _allin_hand()
    loaded = _write_and_load(tmp_path, record)
    engine = replay_hand(loaded)
    for entry in loaded["players"]:
        assert engine.players[entry["seat"] - 1].stack == entry["stack_after"]
    assert engine.pot == 0


def test_replay_bet_then_fold_with_uncalled_return(tmp_path: Path) -> None:
    record = _bet_then_fold_hand()
    loaded = _write_and_load(tmp_path, record)
    engine = replay_hand(loaded)
    for entry in loaded["players"]:
        assert engine.players[entry["seat"] - 1].stack == entry["stack_after"]
    types = [event["type"] for event in loaded["events"]]
    assert "UNCALLED_RETURN" in types


def test_replay_heads_up_after_ai_left(tmp_path: Path) -> None:
    engine = GameEngine(GameConfig(player_count=3), rng=random.Random(3))
    left = engine.players[1]
    left.stack = 0
    left.has_left = True
    engine.session_initial_chips = sum(p.stack for p in engine.players)
    engine.start_hand()
    while not engine.hand_over:
        seat = engine.current_player
        if seat is None:
            break
        engine.apply_action(seat, Action(seat, ActionType.CHECK)) if engine.to_call(seat) == 0 else engine.apply_action(
            seat, Action(seat, ActionType.CALL)
        )
    record = engine.last_hand_record
    assert record is not None
    assert {entry["seat"] for entry in record["players"]} == {1, 3}
    logger = ActionLogger(tmp_path, GameConfig(player_count=3), seed=3, player_names=["You", "AI-Tight", "AI-Rock"])
    logger.write_hand(record)
    line = (tmp_path / logger.session_id / "hands.jsonl").read_text(encoding="utf-8").splitlines()[0]
    replayed = replay_hand(json.loads(line))
    for entry in record["players"]:
        assert replayed.players[entry["seat"] - 1].stack == entry["stack_after"]


def test_replay_detects_corrupted_final_stack(tmp_path: Path) -> None:
    record = _write_and_load(tmp_path, _folded_hand())
    record["players"][0]["stack_after"] += 100
    with pytest.raises(GameStateError):
        replay_hand(record)


def test_finalize_writes_meta_json(tmp_path: Path) -> None:
    logger = ActionLogger(tmp_path, GameConfig(player_count=2), seed=9, player_names=["You", "AI-Tight"])
    logger.write_hand(_folded_hand(seed=9))
    path = logger.finalize({"hands": 1, "profit": 10, "win_rate": 1.0}, aborted=False)
    assert path is not None
    meta = json.loads((path / "meta.json").read_text(encoding="utf-8"))
    assert meta["seed"] == 9
    assert meta["aborted"] is False
    assert meta["abort_event"] is None
    assert meta["hands_written"] == 1
    assert meta["summary"]["hands"] == 1
    assert meta["config"]["player_count"] == 2
    assert meta["started_at"] and meta["ended_at"]


def test_finalize_records_abort_event(tmp_path: Path) -> None:
    logger = ActionLogger(tmp_path, GameConfig(), seed=1)
    path = logger.finalize({"hands": 0}, aborted=True)
    assert path is not None
    meta = json.loads((path / "meta.json").read_text(encoding="utf-8"))
    assert meta["aborted"] is True
    assert meta["abort_event"] == "SESSION_ABORTED"


def test_unwritable_directory_does_not_raise(tmp_path: Path) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        logger = ActionLogger(blocker, GameConfig(), seed=1)
        logger.write_hand(_folded_hand())
        assert logger.finalize({"hands": 0}) is None
    assert logger.write_failed
    assert logger.hands_written == 0
    assert any(issubclass(w.category, RuntimeWarning) for w in caught)
