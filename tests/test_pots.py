from __future__ import annotations

from poker_core.engine import PlayerState, build_side_pots, split_pot_amount


def player(seat: int, invested: int, folded: bool = False) -> PlayerState:
    return PlayerState(
        id=seat,
        name=f"P{seat}",
        seat=seat,
        stack=0,
        total_invested=invested,
        folded=folded,
        allin=True,
    )


def test_three_stack_levels_create_three_side_pots_with_conserved_total() -> None:
    players = [player(1, 100), player(2, 200), player(3, 300)]
    pots = build_side_pots(players)
    assert [p.amount for p in pots] == [300, 200, 100]
    assert [p.eligible_seats for p in pots] == [[1, 2, 3], [2, 3], [3]]
    assert sum(p.amount for p in pots) == 600


def test_folded_money_counts_but_folded_player_is_not_eligible() -> None:
    players = [player(1, 100), player(2, 200, folded=True), player(3, 300)]
    pots = build_side_pots(players)
    assert [p.amount for p in pots] == [300, 200, 100]
    assert pots[0].eligible_seats == [1, 3]
    assert pots[1].eligible_seats == [3]


def test_odd_split_remainder_starts_left_of_button_among_pot_winners() -> None:
    awards = split_pot_amount(101, winners=[1, 3], button=2, eligible=[1, 3])
    assert awards == {3: 51, 1: 50}


def test_each_side_pot_computes_its_own_remainder_order() -> None:
    first = split_pot_amount(3, winners=[1, 2, 3], button=1, eligible=[1, 2, 3])
    second = split_pot_amount(2, winners=[1, 3], button=3, eligible=[1, 3])
    assert first == {2: 1, 3: 1, 1: 1}
    assert second == {1: 1, 3: 1}
