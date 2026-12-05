from __future__ import annotations

import random
import time

import pytest

from poker_core.ai import RuleAI
from poker_core.cards import Action, ActionType, Card, full_deck, parse_cards
from poker_core.config import GameConfig
from poker_core.engine import GameEngine, Observation
from poker_core.errors import GameStateError


def test_random_walk_accepts_1000_legal_actions() -> None:
    """1000 个随机合法状态下 legal_actions() 均可被 apply_action() 接受。"""
    rng = random.Random(5)
    applied = 0
    seed = 100
    while applied < 1000:
        engine = GameEngine(GameConfig(player_count=3 if seed % 2 == 0 else 2), rng=random.Random(seed))
        seed += 1
        while not engine.session_over and applied < 1000:
            engine.start_hand()
            while not engine.hand_over:
                seat = engine.current_player
                if seat is None:
                    break
                actions = engine.legal_actions(seat)
                assert actions, "轮到某位玩家行动时必须至少有一个合法动作"
                engine.apply_action(seat, rng.choice(actions))
                applied += 1
        if applied < 1000 and engine.session_over:
            continue
    assert applied >= 1000


def test_ai_outputs_legal_actions_on_1000_observations() -> None:
    """1000 个 Observation 下 AI 输出均为合法动作且被引擎接受。"""
    rng = random.Random(7)
    ai = RuleAI(random.Random(8), "normal")
    decisions = 0
    seed = 200
    while decisions < 1000:
        engine = GameEngine(GameConfig(player_count=3 if seed % 2 == 0 else 2), rng=random.Random(seed))
        seed += 1
        while not engine.session_over and decisions < 1000:
            engine.start_hand()
            while not engine.hand_over:
                seat = engine.current_player
                if seat is None:
                    break
                if seat == 1:
                    engine.apply_action(seat, rng.choice(engine.legal_actions(seat)))
                else:
                    observation = engine.snapshot(seat)
                    legal_types = {action.type for action in observation.legal_actions}
                    action = ai.decide(observation)
                    assert action.type in legal_types, f"AI 输出了当前不合法的动作 {action}"
                    engine.apply_action(seat, action)
                    decisions += 1


def _passive_action(engine: GameEngine, seat: int) -> Action:
    actions = engine.legal_actions(seat)
    for action_type in (ActionType.CHECK, ActionType.CALL, ActionType.FOLD):
        for action in actions:
            if action.type == action_type:
                return action
    return actions[0]


def test_heads_up_after_ai_leaves_for_twenty_hands() -> None:
    """AI 破产离场后转单挑连打 20 手：按钮交替、不访问空座位、正常底池 30。"""
    engine = GameEngine(GameConfig(player_count=3), rng=random.Random(9))
    engine.players[1].stack = 0
    engine.players[1].has_left = True
    engine.session_initial_chips = sum(p.stack for p in engine.players)
    rng = random.Random(10)
    buttons: list[int] = []
    starting_pots: list[int] = []
    for _ in range(20):
        engine.start_hand()
        buttons.append(engine.button)
        starting_pots.append(engine.pot)
        assert not engine.players[1].in_hand, "已离场座位不应再参与牌局"
        while not engine.hand_over:
            seat = engine.current_player
            if seat is None:
                break
            engine.apply_action(seat, _passive_action(engine, seat))
    assert all(button in {1, 3} for button in buttons)
    assert buttons[:4] == [1, 3, 1, 3], "单挑按钮应按 1/3 交替"
    assert starting_pots == [30] * 20, "正常两人局起始底池应为 30"


def test_session_ends_when_player_busts() -> None:
    """玩家破产（与 AI 同手归零场景）后本场判负并结束，状态保持一致。"""
    engine = GameEngine(GameConfig(player_count=2, starting_stack=40), rng=random.Random(4))
    rng = random.Random(11)
    hands = 0
    while not engine.session_over:
        engine.start_hand()
        hands += 1
        assert hands <= 50, "破产路径应在 50 手内结束"
        while not engine.hand_over:
            seat = engine.current_player
            if seat is None:
                break
            engine.apply_action(seat, _passive_action(engine, seat))
        engine.assert_chip_conservation()
    assert hands >= 1
    assert all(p.stack >= 0 for p in engine.players)
    assert engine.session_summary()["session_over"] is True


def test_river_two_opponent_equity_under_100ms() -> None:
    """3 人局河牌精确枚举单次决策耗时应低于 Guide 要求的 100ms。"""
    ai = RuleAI(random.Random(1), "normal")
    board = parse_cards("As Kd 9h 8c 7s")
    hero = parse_cards("Jh Ts")
    remaining = [card for card in full_deck() if card not in set(hero) | set(board)]
    legal = (
        Action(2, ActionType.FOLD),
        Action(2, ActionType.CHECK),
        Action(2, ActionType.BET, 10),
        Action(2, ActionType.ALLIN, 1000),
    )
    observation = Observation(
        player_id=2,
        seat=2,
        name="AI-Tight",
        hole_cards=tuple(hero),
        board=tuple(board),
        position="BTN+1",
        pot_total=100,
        to_call=0,
        effective_stack=1000,
        active_players=3,
        street="RIVER",
        history=(),
        stack=1000,
        current_bet=0,
        min_bet=10,
        min_raise_to=None,
        button_seat=1,
        legal_actions=legal,
    )
    ai._river_equity(observation, remaining, 2)  # 预热评估缓存
    timings = []
    for _ in range(5):
        start = time.perf_counter()
        ai._river_equity(observation, remaining, 2)
        timings.append(time.perf_counter() - start)
    timings.sort()
    assert timings[len(timings) // 2] < 0.1, f"河牌双对手枚举中位耗时 {timings[len(timings) // 2] * 1000:.1f}ms 超过 100ms"


@pytest.mark.parametrize("seed", [13, 14])
def test_multi_hand_replay_from_engine_records(seed: int) -> None:
    """连续多手记录逐条重放，最终筹码与记录一致（含破产离场后的人局变化）。"""
    from poker_core.log import replay_hand

    engine = GameEngine(GameConfig(player_count=3), rng=random.Random(seed))
    rng = random.Random(seed + 500)
    records = []
    for _ in range(12):
        if engine.session_over:
            break
        engine.start_hand()
        while not engine.hand_over:
            seat = engine.current_player
            if seat is None:
                break
            engine.apply_action(seat, rng.choice(engine.legal_actions(seat)))
        records.append(engine.last_hand_record)
        assert records[-1] is not None
    assert len(records) >= 2
    for record in records:
        replayed = replay_hand(record)
        for entry in record["players"]:
            assert replayed.players[entry["seat"] - 1].stack == entry["stack_after"]
