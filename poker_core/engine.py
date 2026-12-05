from __future__ import annotations

import random
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Iterable

from poker_core.cards import Action, ActionType, Card, Deck
from poker_core.config import GameConfig
from poker_core.errors import GameStateError, IllegalActionError
from poker_core.evaluator import HandRank, compare_hands, evaluate_hand


class Street(str, Enum):
    INIT = "INIT"
    PREFLOP = "PREFLOP"
    FLOP = "FLOP"
    TURN = "TURN"
    RIVER = "RIVER"
    SHOWDOWN = "SHOWDOWN"
    SETTLE = "SETTLE"
    HAND_OVER = "HAND_OVER"


@dataclass(slots=True)
class PlayerState:
    id: int
    name: str
    seat: int
    stack: int
    hole_cards: list[Card] = field(default_factory=list)
    street_bet: int = 0
    total_invested: int = 0
    folded: bool = False
    allin: bool = False
    acted_this_round: bool = False
    in_hand: bool = False
    has_left: bool = False
    stack_before: int = 0
    last_seen_bet: int = 0
    hands_played: int = 0
    hands_won: int = 0
    max_downswing: int = 0


@dataclass(slots=True)
class SidePot:
    amount: int
    eligible_seats: list[int]
    level: int = 0
    winner_seats: list[int] = field(default_factory=list)
    share: int = 0


@dataclass(frozen=True, slots=True)
class Observation:
    player_id: int
    seat: int
    name: str
    hole_cards: tuple[Card, ...]
    board: tuple[Card, ...]
    position: str
    pot_total: int
    to_call: int
    effective_stack: int
    active_players: int
    street: str
    history: tuple[dict[str, Any], ...]
    stack: int
    current_bet: int
    min_bet: int
    min_raise_to: int | None
    button_seat: int
    legal_actions: tuple[Action, ...]

    def visible_card_strings(self) -> tuple[str, ...]:
        return tuple(str(card) for card in (*self.hole_cards, *self.board))


@dataclass(slots=True)
class HandState:
    hand_id: int
    button: int
    street: Street
    board: list[Card]
    pot: int
    current_bet: int
    last_raise_increment: int
    players: list[PlayerState]
    action_history: list[dict[str, Any]]
    side_pots: list[SidePot]


def build_side_pots(players: Iterable[PlayerState]) -> list[SidePot]:
    participants = [p for p in players if p.in_hand or p.total_invested > 0]
    levels = sorted({p.total_invested for p in participants if p.total_invested > 0})
    pots: list[SidePot] = []
    previous = 0
    carry = 0
    for level in levels:
        amount = carry + sum(max(0, min(p.total_invested, level) - previous) for p in participants)
        eligible = [p.seat for p in participants if not p.folded and p.total_invested >= level]
        previous = level
        if amount == 0:
            continue
        if not eligible:
            carry = amount
            continue
        pots.append(SidePot(amount=amount, eligible_seats=eligible, level=level))
        carry = 0
    if carry:
        if not pots:
            raise GameStateError("Pot has no eligible player")
        pots[-1].amount += carry
    return pots


def split_pot_amount(amount: int, winners: list[int], button: int, eligible: list[int]) -> dict[int, int]:
    if amount < 0 or not winners:
        raise ValueError("A pot split needs a nonnegative amount and at least one winner")
    winner_set = set(winners)
    ordered = sorted(
        (seat for seat in eligible if seat in winner_set),
        key=lambda seat: (seat - button - 1) % 100,
    )
    share, remainder = divmod(amount, len(winners))
    awards = {seat: share for seat in winners}
    for seat in ordered[:remainder]:
        awards[seat] += 1
    return awards


class GameEngine:
    """UI-independent short-deck game state machine."""

    def __init__(
        self,
        config: GameConfig | None = None,
        rng: random.Random | None = None,
        deck_order: Iterable[Card] | None = None,
    ) -> None:
        self.config = config or GameConfig()
        self.config.validate()
        self.rng = rng or random.Random(0)
        self._fixed_deck_order = tuple(deck_order) if deck_order is not None else None
        names = ["You", "AI-Tight", "AI-Rock"]
        self.players = [
            PlayerState(id=seat + 1, name=names[seat], seat=seat + 1, stack=self.config.starting_stack)
            for seat in range(self.config.player_count)
        ]
        self.session_initial_chips = sum(p.stack for p in self.players)
        self.button = 0
        self.hand_id = 0
        self.street = Street.INIT
        self.board: list[Card] = []
        self.pot = 0
        self.current_bet = 0
        self.last_raise_increment = self.config.ante
        self.current_player: int | None = None
        self.hand_over = True
        self.session_over = False
        self.events: list[dict[str, Any]] = []
        self.action_history: list[dict[str, Any]] = []
        self.side_pots: list[SidePot] = []
        self.hand_ranks: dict[int, HandRank] = {}
        self.pot_results: list[dict[str, Any]] = []
        self.last_hand_record: dict[str, Any] | None = None
        self.hand_winners: set[int] = set()
        self.returned = 0
        self._deck: Deck | None = None
        self._initial_deck_order: tuple[Card, ...] = ()
        self._board_by_street: dict[str, list[str]] = {}
        self._streets_log: list[dict[str, Any]] = []
        self._hand_comment = ""

    @property
    def pot_total(self) -> int:
        return self.pot

    def _player(self, seat: int) -> PlayerState:
        if not 1 <= seat <= len(self.players):
            raise IllegalActionError(f"未知座位 {seat}")
        return self.players[seat - 1]

    def _active_seats(self) -> list[int]:
        return [p.seat for p in self.players if not p.has_left and p.stack > 0]

    def _next_seat(self, seat: int, predicate) -> int | None:
        for offset in range(1, len(self.players) + 1):
            candidate = (seat - 1 + offset) % len(self.players) + 1
            if predicate(self.players[candidate - 1]):
                return candidate
        return None

    def _emit(self, event_type: str, **data: Any) -> dict[str, Any]:
        event = {"type": event_type, "hand_id": self.hand_id, **data}
        self.events.append(event)
        return event

    def start_hand(self) -> list[dict[str, Any]]:
        if self.session_over:
            raise GameStateError("本场已经结束")
        active = self._active_seats()
        if len(active) < 2:
            self.session_over = True
            raise GameStateError("在场玩家不足两人")
        self.hand_id += 1
        self.hand_over = False
        self.street = Street.PREFLOP
        self.board = []
        self.pot = 0
        self.current_bet = 0
        self.last_raise_increment = self.config.button_blind or self.config.ante
        self.events = []
        self.action_history = []
        self.side_pots = []
        self.hand_ranks = {}
        self.pot_results = []
        self.hand_winners = set()
        self.returned = 0
        self.last_hand_record = None
        self._board_by_street = {"PREFLOP": []}
        self._streets_log = [{"name": "PREFLOP", "actions": self.action_history}]
        self.button = self._next_seat(self.button, lambda p: p.seat in active)
        assert self.button is not None
        for p in self.players:
            p.in_hand = p.seat in active
            p.hole_cards = []
            p.street_bet = 0
            p.total_invested = 0
            p.folded = False
            p.allin = False
            p.acted_this_round = False
            p.last_seen_bet = 0
            p.stack_before = p.stack
        self._emit("HAND_START", button_seat=self.button, active_seats=active)
        for p in self.players:
            if not p.in_hand:
                continue
            paid = self._pay(p, self.config.ante, live=False)
            p.allin = p.stack == 0
            self._emit("POST_ANTE", seat=p.seat, amount=paid, pot_after=self.pot)
        button_player = self.players[self.button - 1]
        if button_player.in_hand and button_player.stack > 0 and self.config.button_blind > 0:
            paid = self._pay(button_player, self.config.button_blind, live=True)
            button_player.allin = button_player.stack == 0
            self._emit("POST_BLIND", seat=self.button, amount=paid, pot_after=self.pot)
        self.current_bet = max((p.street_bet for p in self.players if p.in_hand), default=0)
        self._deck = Deck(self.rng, self._fixed_deck_order)
        self._initial_deck_order = self._deck.order
        deal_order: list[int] = []
        seat = self.button
        for _ in active:
            seat = self._next_seat(seat, lambda p: p.in_hand)
            assert seat is not None
            deal_order.append(seat)
        for _ in range(2):
            for seat in deal_order:
                self.players[seat - 1].hole_cards.extend(self._deck.deal())
        for seat in active:
            self._emit("DEAL_HOLE", seat=seat, cards=[str(c) for c in self.players[seat - 1].hole_cards])
        actionable = [p for p in self.players if self._can_act(p)]
        if not actionable or (
            len(actionable) == 1
            and any(p.in_hand and p.allin and not p.folded for p in self.players)
            and self.to_call(actionable[0].seat) == 0
        ):
            self._runout_and_showdown()
        else:
            self.current_player = self._next_actor(self.button)
        self.assert_chip_conservation()
        return list(self.events)

    def _pay(self, player: PlayerState, requested: int, live: bool) -> int:
        paid = min(max(0, requested), player.stack)
        player.stack -= paid
        player.total_invested += paid
        self.pot += paid
        if live:
            player.street_bet += paid
        return paid

    def _can_act(self, player: PlayerState) -> bool:
        return player.in_hand and not player.has_left and not player.folded and not player.allin and player.stack > 0

    def _next_actor(self, after_seat: int) -> int | None:
        return self._next_seat(
            after_seat,
            lambda p: self._can_act(p) and (not p.acted_this_round or p.street_bet < self.current_bet),
        )

    def to_call(self, player_id: int) -> int:
        player = self._player(player_id)
        return max(0, self.current_bet - player.street_bet)

    def _raise_allowed(self, player: PlayerState) -> bool:
        if not player.acted_this_round:
            return True
        faced = self.current_bet - player.last_seen_bet
        return faced >= self.last_raise_increment

    def _minimum_raise_to(self) -> int:
        return self.current_bet + self.last_raise_increment

    def legal_actions(self, player_id: int) -> list[Action]:
        if self.hand_over or self.current_player != player_id:
            return []
        player = self._player(player_id)
        if not self._can_act(player):
            return []
        to_call = self.to_call(player_id)
        actions = [Action(player_id, ActionType.FOLD)]
        if to_call == 0:
            actions.append(Action(player_id, ActionType.CHECK))
        else:
            actions.append(Action(player_id, ActionType.CALL, min(to_call, player.stack)))
        max_target = player.street_bet + player.stack
        if player.stack > to_call:
            if self.current_bet == 0:
                if max_target >= self.config.ante:
                    actions.append(Action(player_id, ActionType.BET, self.config.ante))
            elif self._raise_allowed(player) and max_target >= self._minimum_raise_to():
                actions.append(Action(player_id, ActionType.RAISE, self._minimum_raise_to()))
        if player.stack > 0:
            actions.append(Action(player_id, ActionType.ALLIN, max_target))
        return actions

    def apply_action(self, player_id: int, action: Action) -> list[dict[str, Any]]:
        if self.hand_over or self.current_player != player_id or action.player_id != player_id:
            raise IllegalActionError("现在不是该玩家的行动时机")
        player = self._player(player_id)
        legal_types = {candidate.type for candidate in self.legal_actions(player_id)}
        if action.type not in legal_types:
            if action.type == ActionType.CHECK:
                raise IllegalActionError(f"现在不能过牌，需跟注 {self.to_call(player_id)} 或弃牌")
            if action.type == ActionType.BET and self.current_bet > 0:
                raise IllegalActionError("当前已有下注，请使用 r 加注到目标金额")
            if action.type == ActionType.RAISE and self.current_bet == 0:
                raise IllegalActionError("当前无人下注，请使用 b 下注")
            raise IllegalActionError("该动作当前不合法")
        event_start = len(self.events)
        to_call = self.to_call(player_id)
        max_target = player.street_bet + player.stack
        paid = 0
        target: int | None = None
        if action.type == ActionType.FOLD:
            player.folded = True
            player.acted_this_round = True
        elif action.type == ActionType.CHECK:
            player.acted_this_round = True
            player.last_seen_bet = self.current_bet
        elif action.type == ActionType.CALL:
            paid = self._pay(player, to_call, live=True)
            player.allin = player.stack == 0
            player.acted_this_round = True
            player.last_seen_bet = self.current_bet
        else:
            if action.type == ActionType.ALLIN:
                target = max_target
                if action.amount is not None and action.amount != target:
                    raise IllegalActionError(f"全下金额由剩余筹码决定，本街目标应为 {target}")
            else:
                target = action.amount
                if type(target) is not int or target <= 0:
                    raise IllegalActionError("金额必须为正整数")
                if target > max_target:
                    raise IllegalActionError("下注额超过筹码，可用 a 全下")
                if action.type == ActionType.BET:
                    if self.current_bet != 0:
                        raise IllegalActionError("当前已有下注，请使用加注")
                    if target < self.config.ante:
                        raise IllegalActionError(f"下注额不足。最小 {self.config.ante}")
                elif action.type == ActionType.RAISE:
                    if target <= self.current_bet:
                        raise IllegalActionError("加注目标必须高于当前注额")
                    if not self._raise_allowed(player):
                        raise IllegalActionError("短码加注未重开你的加注权，只能跟注或弃牌")
                    minimum = self._minimum_raise_to()
                    if target < minimum:
                        raise IllegalActionError(
                            f"加注额不足。最小加注到 {minimum}（当前注 {self.current_bet}，最小增量 {self.last_raise_increment}）"
                        )
            assert target is not None
            paid = self._pay(player, target - player.street_bet, live=True)
            previous_bet = self.current_bet
            if target > previous_bet:
                increment = target - previous_bet
                full_raise = increment >= (self.config.ante if previous_bet == 0 else self.last_raise_increment)
                if full_raise:
                    self.last_raise_increment = increment
                    for other in self.players:
                        if other.seat != player.seat and self._can_act(other):
                            other.acted_this_round = False
                else:
                    for other in self.players:
                        if other.seat == player.seat or not self._can_act(other) or not other.acted_this_round:
                            continue
                        if target - other.last_seen_bet >= self.last_raise_increment:
                            other.acted_this_round = False
                self.current_bet = target
            player.allin = player.stack == 0
            player.acted_this_round = True
            player.last_seen_bet = self.current_bet
        record = {
            "seat": player.seat,
            "type": action.type.value,
            "amount": target if target is not None else paid,
            "pot_after": self.pot,
            "to_call_after": self.to_call(player.seat),
        }
        self.action_history.append(record)
        self._emit("ACTION", street=self.street.value, **record)
        self.assert_chip_conservation()
        contenders = [p for p in self.players if p.in_hand and not p.folded]
        if len(contenders) == 1:
            self._return_uncalled()
            self._settle_without_showdown(contenders[0])
        elif self._street_complete():
            self._finish_street()
        else:
            self.current_player = self._next_actor(player.seat)
            if self.current_player is None:
                self._finish_street()
        self.assert_chip_conservation()
        return self.events[event_start:]

    def _street_complete(self) -> bool:
        actionable = [p for p in self.players if p.in_hand and not p.folded and not p.allin]
        return all(p.acted_this_round and p.street_bet == self.current_bet for p in actionable)

    def _return_uncalled(self) -> None:
        participants = [p for p in self.players if p.in_hand]
        if not participants:
            return
        highest = max(p.street_bet for p in participants)
        if highest == 0:
            return
        top = [p for p in participants if p.street_bet == highest]
        if len(top) != 1 or top[0].folded:
            return
        recipient = top[0]
        second = max((p.street_bet for p in participants if p.seat != recipient.seat), default=0)
        amount = highest - second
        if amount <= 0:
            return
        recipient.street_bet -= amount
        recipient.total_invested -= amount
        recipient.stack += amount
        self.pot -= amount
        self.returned += amount
        self.current_bet = max(p.street_bet for p in participants)
        self._emit("UNCALLED_RETURN", seat=recipient.seat, amount=amount, pot_after=self.pot)

    def _reset_street_bets(self) -> None:
        for p in self.players:
            p.street_bet = 0
            p.acted_this_round = False
            p.last_seen_bet = 0
        self.current_bet = 0
        self.last_raise_increment = self.config.ante

    def _finish_street(self) -> None:
        self._emit("STREET_END", street=self.street.value, pot_after=self.pot)
        self._return_uncalled()
        self._reset_street_bets()
        if self.street == Street.RIVER:
            self._showdown()
            return
        self._deal_next_street()
        actionable = [p for p in self.players if self._can_act(p)]
        if len(actionable) <= 1:
            self._runout_and_showdown()
        else:
            self.current_player = self._next_actor(self.button)

    def _deal_next_street(self) -> None:
        if self._deck is None:
            raise GameStateError("牌组尚未初始化")
        counts = {Street.PREFLOP: (Street.FLOP, 3), Street.FLOP: (Street.TURN, 1), Street.TURN: (Street.RIVER, 1)}
        if self.street not in counts:
            raise GameStateError("当前街不能继续发牌")
        self.street, count = counts[self.street]
        cards = self._deck.deal(count)
        self.board.extend(cards)
        self._board_by_street[self.street.value] = [str(card) for card in cards]
        self._streets_log.append({"name": self.street.value, "actions": []})
        self.action_history = self._streets_log[-1]["actions"]
        self._emit("DEAL_BOARD", street=self.street.value, cards=[str(card) for card in cards])

    def _runout_and_showdown(self) -> None:
        self.current_player = None
        while len(self.board) < 5:
            self._deal_next_street()
        self._showdown()

    def _showdown(self) -> None:
        self.street = Street.SHOWDOWN
        contenders = [p for p in self.players if p.in_hand and not p.folded]
        self.hand_ranks = {p.seat: evaluate_hand([*p.hole_cards, *self.board]) for p in contenders}
        self._emit(
            "SHOWDOWN",
            hands=[{"seat": p.seat, "cards": [str(c) for c in p.hole_cards], "hand_rank": self.hand_ranks[p.seat].to_dict()} for p in contenders],
        )
        self.side_pots = build_side_pots(self.players)
        for pot in self.side_pots:
            self._emit("SIDE_POT_CREATE", amount=pot.amount, eligible_seats=list(pot.eligible_seats), level=pot.level)
            ranked = [p for p in contenders if p.seat in pot.eligible_seats]
            best = max(self.hand_ranks[p.seat] for p in ranked)
            winners = [p.seat for p in ranked if compare_hands(self.hand_ranks[p.seat], best) == 0]
            awards = split_pot_amount(pot.amount, winners, self.button, pot.eligible_seats)
            pot.winner_seats = winners
            pot.share = pot.amount // len(winners)
            for seat, amount in awards.items():
                self.players[seat - 1].stack += amount
                self.pot -= amount
                self.hand_winners.add(seat)
            result = {
                "amount": pot.amount,
                "eligible_seats": list(pot.eligible_seats),
                "winner_seats": winners,
                "share": pot.share,
                "awards": awards,
            }
            self.pot_results.append(result)
            self._emit("POT_AWARD", **result)
        if self.pot != 0:
            raise GameStateError(f"底池结算后仍有 {self.pot} 筹码")
        self._complete_hand()

    def _settle_without_showdown(self, winner: PlayerState) -> None:
        amount = self.pot
        winner.stack += amount
        self.pot = 0
        self.hand_winners = {winner.seat}
        result = {"amount": amount, "eligible_seats": [winner.seat], "winner_seats": [winner.seat], "share": amount, "awards": {winner.seat: amount}}
        self.pot_results = [result]
        self._emit("POT_AWARD", **result)
        self._complete_hand()

    def _complete_hand(self) -> None:
        self.street = Street.SETTLE
        results = []
        for p in self.players:
            if not p.in_hand:
                continue
            delta = p.stack - p.stack_before
            p.hands_played += 1
            if p.seat in self.hand_winners:
                p.hands_won += 1
            p.max_downswing = min(p.max_downswing, delta)
            results.append({
                "seat": p.seat,
                "hand_rank": self.hand_ranks[p.seat].to_dict() if p.seat in self.hand_ranks else None,
                "delta": delta,
            })
        self._emit("HAND_END", results=results)
        if self.players[0].stack == 0:
            self.session_over = True
        for p in self.players[1:]:
            if p.in_hand and p.stack == 0 and not p.has_left:
                self._emit("PLAYER_LEFT", seat=p.seat, final_stack=0, hand_id=self.hand_id, reason="bust")
                p.has_left = True
        if all(p.has_left or p.stack == 0 for p in self.players[1:]):
            self.session_over = True
        if self.session_over:
            self._emit("SESSION_END", reason="player_bust" if self.players[0].stack == 0 else "all_opponents_left")
        self.street = Street.HAND_OVER
        self.hand_over = True
        self.current_player = None
        self.last_hand_record = self._build_hand_record(results)
        self.assert_chip_conservation()

    def _build_hand_record(self, results: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "schema_version": "1.0",
            "hand_id": self.hand_id,
            "session_id": "",
            "seed": None,
            "hand_seed": None,
            "config": self.config.to_dict(),
            "button_seat": self.button,
            "deck_order": [str(card) for card in self._initial_deck_order],
            "players": [
                {
                    "seat": p.seat,
                    "name": p.name,
                    "stack_before": p.stack_before,
                    "stack_after": p.stack,
                    "delta": p.stack - p.stack_before,
                    "hole_cards": [str(c) for c in p.hole_cards],
                    "folded": p.folded,
                    "allin": p.allin,
                }
                for p in self.players if p.in_hand
            ],
            "board": self._board_by_street,
            "streets": self._streets_log,
            "pots": self.pot_results,
            "results": results,
            "events": list(self.events),
        }

    def snapshot(self, player_id: int) -> Observation:
        player = self._player(player_id)
        opponents = [p for p in self.players if p.seat != player_id and p.in_hand and not p.folded]
        effective = min(player.stack, max((p.stack for p in opponents), default=0))
        active_count = sum(1 for p in self.players if p.in_hand and not p.folded)
        position_offset = (player.seat - self.button) % len(self.players)
        position = "BTN" if position_offset == 0 else f"BTN+{position_offset}"
        return Observation(
            player_id=player.id,
            seat=player.seat,
            name=player.name,
            hole_cards=tuple(player.hole_cards),
            board=tuple(self.board),
            position=position,
            pot_total=self.pot_total,
            to_call=self.to_call(player_id),
            effective_stack=effective,
            active_players=active_count,
            street=self.street.value,
            history=tuple(dict(item) for item in self.action_history),
            stack=player.stack,
            current_bet=self.current_bet,
            min_bet=self.config.ante,
            min_raise_to=self._minimum_raise_to() if self.current_bet > 0 else None,
            button_seat=self.button,
            legal_actions=tuple(self.legal_actions(player_id)),
        )

    def assert_chip_conservation(self) -> None:
        if any(p.stack < 0 or p.street_bet < 0 or p.total_invested < 0 for p in self.players):
            raise GameStateError("出现负筹码")
        total = sum(p.stack for p in self.players) + self.pot
        if total != self.session_initial_chips:
            raise GameStateError(f"筹码不守恒：{total} != {self.session_initial_chips}")

    def session_summary(self) -> dict[str, Any]:
        human = self.players[0]
        return {
            "hands": human.hands_played,
            "profit": human.stack - self.config.starting_stack,
            "win_rate": human.hands_won / human.hands_played if human.hands_played else 0.0,
            "max_downswing": human.max_downswing,
            "session_over": self.session_over,
        }
