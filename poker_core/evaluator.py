from __future__ import annotations

from collections import Counter
from functools import lru_cache, total_ordering
from itertools import combinations, zip_longest
from typing import Iterable

from poker_core.cards import Card, RANK_LABELS

CATEGORY_NAMES = {
    0: "高牌（High Card）",
    1: "一对（One Pair）",
    2: "两对（Two Pair）",
    3: "三条（Three of a Kind）",
    4: "顺子（Straight）",
    5: "葫芦（Full House）",
    6: "同花（Flush）",
    7: "四条（Four of a Kind）",
    8: "同花顺（Straight Flush）",
}


@total_ordering
class HandRank:
    """Comparable five-card strength, including display metadata."""

    __slots__ = ("category", "tiebreak", "best_five", "name_zh")

    def __init__(self, category: int, tiebreak: tuple[int, ...], best_five: list[Card], name_zh: str) -> None:
        self.category = category
        self.tiebreak = tuple(tiebreak)
        self.best_five = list(best_five)
        self.name_zh = name_zh

    def __repr__(self) -> str:
        return f"HandRank(category={self.category}, tiebreak={self.tiebreak}, name_zh={self.name_zh!r})"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, HandRank) and compare_hands(self, other) == 0

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, HandRank):
            return NotImplemented
        return compare_hands(self, other) < 0

    def __hash__(self) -> int:
        return hash((self.category, self.tiebreak))

    def to_dict(self) -> dict[str, object]:
        return {
            "category": self.category,
            "tiebreak": list(self.tiebreak),
            "best_five": [str(card) for card in self.best_five],
            "name_zh": self.name_zh,
        }


def compare_hands(a: HandRank, b: HandRank) -> int:
    if a.category != b.category:
        return 1 if a.category > b.category else -1
    for left, right in zip_longest(a.tiebreak, b.tiebreak, fillvalue=0):
        if left != right:
            return 1 if left > right else -1
    return 0


def _label(rank: int) -> str:
    return RANK_LABELS[rank]


def _straight_high(ranks: Iterable[int]) -> int | None:
    unique = set(ranks)
    if unique == {14, 6, 7, 8, 9}:
        return 9
    if len(unique) != 5:
        return None
    high = max(unique)
    if high - min(unique) == 4:
        return high
    return None


@lru_cache(maxsize=None)
def _evaluate_five(cards: tuple[Card, ...]) -> HandRank:
    ranks = sorted((card.rank for card in cards), reverse=True)
    counts = Counter(ranks)
    groups = sorted(counts.items(), key=lambda item: (-item[1], -item[0]))
    flush = len({card.suit for card in cards}) == 1
    straight_high = _straight_high(ranks)

    if flush and straight_high is not None:
        return HandRank(8, (straight_high,), list(cards), f"同花顺（Straight Flush，{_label(straight_high)} 高）")
    if groups[0][1] == 4:
        quad = groups[0][0]
        kicker = groups[1][0]
        return HandRank(7, (quad, kicker), list(cards), f"四条（Four of a Kind，{_label(quad)}）")
    if flush:
        return HandRank(6, tuple(ranks), list(cards), f"同花（Flush，{_label(ranks[0])} 高）")
    if groups[0][1] == 3 and groups[1][1] == 2:
        trips, pair = groups[0][0], groups[1][0]
        return HandRank(5, (trips, pair), list(cards), f"葫芦（Full House，{_label(trips)} 带 {_label(pair)}）")
    if straight_high is not None:
        return HandRank(4, (straight_high,), list(cards), f"顺子（Straight，{_label(straight_high)} 高）")
    if groups[0][1] == 3:
        trips = groups[0][0]
        kickers = sorted((rank for rank in ranks if rank != trips), reverse=True)
        return HandRank(3, (trips, *kickers), list(cards), f"三条（Three of a Kind，{_label(trips)}）")
    if groups[0][1] == 2 and groups[1][1] == 2:
        high_pair, low_pair = groups[0][0], groups[1][0]
        kicker = groups[2][0]
        return HandRank(2, (high_pair, low_pair, kicker), list(cards), f"两对（Two Pair，{_label(high_pair)} 带 {_label(low_pair)}）")
    if groups[0][1] == 2:
        pair = groups[0][0]
        kickers = sorted((rank for rank in ranks if rank != pair), reverse=True)
        return HandRank(1, (pair, *kickers), list(cards), f"一对（One Pair，{_label(pair)}）")
    return HandRank(0, tuple(ranks), list(cards), f"高牌（High Card，{_label(ranks[0])} 高）")


def evaluate_hand(cards: list[Card]) -> HandRank:
    if not 5 <= len(cards) <= 7:
        raise ValueError("evaluate_hand requires 5 to 7 cards")
    if len(set(cards)) != len(cards):
        raise ValueError("Duplicate cards are not allowed")
    combinations_to_evaluate = combinations(cards, 5)
    best: HandRank | None = None
    for five in combinations_to_evaluate:
        candidate = _evaluate_five(five)
        if best is None or compare_hands(candidate, best) > 0:
            best = candidate
    assert best is not None
    return best
