from __future__ import annotations

from poker_core.comment import PlayerActionContext, SessionContext, generate_comment


def _ctx(**kwargs) -> PlayerActionContext:
    defaults = dict(
        street="FLOP",
        position="BTN+1",
        action_type="check",
        amount=None,
        to_call_before=0,
        pot_before=30,
        min_bet=10,
    )
    defaults.update(kwargs)
    return PlayerActionContext(**defaults)


def _record() -> dict:
    return {"hand_id": 1, "players": [], "results": []}


def test_position_mistake_on_button_preflop_fold() -> None:
    actions = [_ctx(street="PREFLOP", position="BTN", action_type="fold", to_call_before=0)]
    text = generate_comment(_record(), actions, SessionContext(hands_played=1, folds=1))
    assert "位置失误（Position Mistake）" in text
    assert "按钮位（Button）" in text


def test_no_position_mistake_when_facing_a_raise() -> None:
    actions = [_ctx(street="PREFLOP", position="BTN", action_type="fold", to_call_before=120)]
    text = generate_comment(_record(), actions, SessionContext(hands_played=1, folds=1))
    assert "Position Mistake" not in text


def test_odds_mistake_on_expensive_call() -> None:
    actions = [_ctx(street="TURN", action_type="call", to_call_before=100, pot_before=90)]
    text = generate_comment(_record(), actions, SessionContext(hands_played=5, folds=2))
    assert "赔率失误（Odds Mistake）" in text
    assert "底池赔率（Pot Odds）" in text


def test_reasonable_call_has_no_odds_comment() -> None:
    actions = [_ctx(street="TURN", action_type="call", to_call_before=20, pot_before=90)]
    text = generate_comment(_record(), actions, SessionContext(hands_played=5, folds=2))
    assert "Odds Mistake" not in text


def test_over_folding_detected_with_session_context() -> None:
    actions = [_ctx(street="FLOP", action_type="fold", position="BTN+2", to_call_before=60)]
    text = generate_comment(_record(), actions, SessionContext(hands_played=20, folds=16))
    assert "过度弃牌（Over-Folding）" in text


def test_over_folding_not_triggered_below_threshold() -> None:
    actions = [_ctx(street="FLOP", action_type="fold", position="BTN+2", to_call_before=60)]
    text = generate_comment(_record(), actions, SessionContext(hands_played=20, folds=10))
    assert "Over-Folding" not in text


def test_over_folding_requires_a_fold_this_hand() -> None:
    actions = [_ctx(street="FLOP", action_type="call", to_call_before=10)]
    text = generate_comment(_record(), actions, SessionContext(hands_played=20, folds=16))
    assert "Over-Folding" not in text


def test_sizing_anomaly_on_tiny_bet() -> None:
    actions = [_ctx(street="FLOP", action_type="bet", amount=10, pot_before=200)]
    text = generate_comment(_record(), actions, SessionContext(hands_played=5, folds=2))
    assert "尺度异常（Sizing Anomaly）" in text


def test_sizing_anomaly_on_tiny_raise() -> None:
    actions = [_ctx(street="RIVER", action_type="raise", amount=25, pot_before=160)]
    text = generate_comment(_record(), actions, SessionContext(hands_played=5, folds=2))
    assert "尺度异常（Sizing Anomaly）" in text


def test_normal_sizing_has_no_comment() -> None:
    actions = [_ctx(street="FLOP", action_type="bet", amount=100, pot_before=200)]
    text = generate_comment(_record(), actions, SessionContext(hands_played=5, folds=2))
    assert "Sizing Anomaly" not in text


def test_small_pot_tiny_bet_is_not_flagged() -> None:
    actions = [_ctx(street="FLOP", action_type="bet", amount=10, pot_before=40)]
    text = generate_comment(_record(), actions, SessionContext(hands_played=5, folds=2))
    assert "Sizing Anomaly" not in text


def test_neutral_comment_fallback() -> None:
    actions = [_ctx(street="FLOP", action_type="check"), _ctx(street="TURN", action_type="call", to_call_before=20, pot_before=80)]
    text = generate_comment(_record(), actions, SessionContext(hands_played=5, folds=1))
    assert text == "本手（Hand）无特别可点评之处。"


def test_empty_action_list_is_neutral() -> None:
    text = generate_comment(_record(), [], SessionContext(hands_played=1, folds=0))
    assert text == "本手（Hand）无特别可点评之处。"


def test_priority_position_beats_odds() -> None:
    actions = [
        _ctx(street="PREFLOP", position="BTN", action_type="fold", to_call_before=0),
        _ctx(street="TURN", action_type="call", to_call_before=100, pot_before=50),
    ]
    text = generate_comment(_record(), actions, SessionContext(hands_played=2, folds=1))
    assert "位置失误（Position Mistake）" in text
