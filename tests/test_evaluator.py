from __future__ import annotations

from collections import Counter
from itertools import combinations

import pytest

from poker_core.cards import Card, full_deck, parse_cards
from poker_core.evaluator import compare_hands, evaluate_hand


def rank(cards: str):
    return evaluate_hand(parse_cards(cards))


def test_short_deck_has_36_cards_without_two_through_five() -> None:
    deck = full_deck()
    assert len(deck) == 36
    assert len(set(deck)) == 36
    assert {card.rank for card in deck} == set(range(6, 15))


def test_straight_flush_is_highest_and_ace_high() -> None:
    result = rank("As Ks Qs Js Ts")
    assert result.category == 8
    assert result.tiebreak == (14,)
    assert len(result.best_five) == 5


def test_four_of_a_kind_uses_kicker() -> None:
    result = rank("Ah Ad Ac As Kd")
    assert result.category == 7
    assert result.tiebreak == (14, 13)


def test_full_house_reports_trips_then_pair() -> None:
    result = rank("9s 9h 9d Kc Ks")
    assert result.category == 5
    assert result.tiebreak == (9, 13)
    assert "9 带 K" in result.name_zh


def test_ace_six_seven_eight_nine_is_nine_high_straight() -> None:
    wheel = rank("Ad 6c 7h 8s 9d")
    ten_high = rank("6c 7d 8h 9s Td")
    assert wheel.category == 4
    assert wheel.tiebreak == (9,)
    assert compare_hands(ten_high, wheel) > 0


def test_short_deck_flush_beats_full_house_and_straight_beats_trips() -> None:
    full_house = rank("9s 9h 9d Kc Ks")
    straight = rank("Ad 6c 7h 8s 9d")
    flush = rank("As Js 8s 7s 6s")
    trips = rank("Qs Qh Qd Ac Ks")
    assert compare_hands(straight, full_house) < 0
    assert compare_hands(flush, full_house) > 0
    assert compare_hands(straight, trips) > 0


def test_pair_kickers_decide_equal_pairs() -> None:
    king_kicker = rank("As Ah Kd 7c 6s")
    queen_kicker = rank("Ad Ac Qh 8s 6d")
    assert compare_hands(king_kicker, queen_kicker) > 0


def test_seven_cards_choose_flush_over_lower_straight() -> None:
    result = rank("As Ks 9s 8s 7s 6d Td")
    assert result.category == 6
    assert result.tiebreak[0] == 14


def test_hand_rank_is_json_serializable_through_to_dict() -> None:
    result = rank("As Ks Qs Js Ts").to_dict()
    assert result["category"] == 8
    assert result["best_five"] == ["As", "Ks", "Qs", "Js", "Ts"]
    assert isinstance(result["tiebreak"], list)


@pytest.mark.parametrize("cards", ["As As Kd Qc Js", "As Ks Qs Js", "2s 3s 4s 5s 6s"])
def test_invalid_evaluator_input_is_rejected(cards: str) -> None:
    with pytest.raises(ValueError):
        rank(cards)


def test_exhaustive_five_card_category_counts_match_short_deck_baseline() -> None:
    expected = {
        8: 24,
        7: 288,
        6: 480,
        5: 1728,
        4: 6120,
        3: 16128,
        2: 36288,
        1: 193536,
        0: 122400,
    }
    counts: Counter[int] = Counter()
    for cards in combinations(full_deck(), 5):
        counts[evaluate_hand(list(cards)).category] += 1
    assert dict(counts) == expected
    assert sum(counts.values()) == 376992
