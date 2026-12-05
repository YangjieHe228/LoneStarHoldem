from __future__ import annotations

import json
import random
import warnings
from datetime import datetime
from pathlib import Path
from typing import Any

from poker_core.cards import Action, ActionType, parse_cards
from poker_core.config import GameConfig
from poker_core.engine import GameEngine
from poker_core.errors import GameStateError


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class ActionLogger:
    """Session logger: one JSON line per hand in ``hands.jsonl`` plus ``meta.json``.

    Disk failures are captured as ``OSError`` and reported as warnings so the
    game itself never breaks on logging problems.
    """

    def __init__(
        self,
        base_dir: Path | str,
        config: GameConfig,
        seed: int,
        player_names: list[str] | None = None,
    ) -> None:
        self.base_dir = Path(base_dir)
        self.config = config
        self.seed = seed
        self.player_names = list(player_names or [])
        self.session_id = f"session_{datetime.now().strftime('%Y%m%d_%H%M%S')}_seed{seed}"
        self.session_dir = self.base_dir / self.session_id
        self.started_at = _now_iso()
        self.hands_written = 0
        self.write_failed = False
        self._hands_path = self.session_dir / "hands.jsonl"
        try:
            self.session_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self._warn(exc)

    def _warn(self, exc: OSError) -> None:
        self.write_failed = True
        warnings.warn(
            f"日志写入失败（Log Write Failed）：{exc}；牌局继续，本会话日志不落盘",
            RuntimeWarning,
            stacklevel=2,
        )

    def write_hand(self, hand: dict[str, Any]) -> None:
        if self.write_failed:
            return
        record = dict(hand)
        record["session_id"] = self.session_id
        record["seed"] = self.seed
        record["hand_seed"] = self.seed
        try:
            with self._hands_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError as exc:
            self._warn(exc)
            return
        self.hands_written += 1

    def finalize(self, summary: dict[str, Any], aborted: bool = False) -> Path | None:
        if self.write_failed:
            return None
        meta: dict[str, Any] = {
            "session_id": self.session_id,
            "seed": self.seed,
            "started_at": self.started_at,
            "ended_at": _now_iso(),
            "aborted": aborted,
            "abort_event": "SESSION_ABORTED" if aborted else None,
            "config": self.config.to_dict(),
            "players": self.player_names,
            "hands_written": self.hands_written,
            "summary": summary,
        }
        try:
            with (self.session_dir / "meta.json").open("w", encoding="utf-8") as fh:
                json.dump(meta, fh, ensure_ascii=False, indent=2)
        except OSError as exc:
            self._warn(exc)
            return None
        return self.session_dir


def _config_from_record(raw: dict[str, Any]) -> GameConfig:
    return GameConfig(
        ante=raw["ante"],
        button_blind=raw["button_blind"],
        starting_stack=raw["starting_stack"],
        player_count=raw["player_count"],
        ai_difficulty=raw.get("ai_difficulty", "normal"),
        bust_policy=raw.get("bust_policy", "ai_leaves"),
        show_comment=raw.get("show_comment", True),
    )


def _button_predecessor(active_seats: list[int], button: int, seat_count: int) -> int:
    for offset in range(1, seat_count + 1):
        candidate = (button - 1 - offset) % seat_count + 1
        if candidate in active_seats:
            return candidate
    raise GameStateError("重放失败：无法定位上一手按钮位置")


def replay_hand(record: dict[str, Any]) -> GameEngine:
    """Rebuild a hand from its JSON log record and replay every action.

    The deck order, per-seat stacks, button rotation and betting sequence come
    from the record; the final stacks are asserted against ``stack_after``.
    """
    config = _config_from_record(record["config"])
    deck_order = tuple(parse_cards(" ".join(record["deck_order"])))
    engine = GameEngine(config, rng=random.Random(record.get("seed") or 0), deck_order=deck_order)
    entries = {entry["seat"]: entry for entry in record["players"]}
    total = 0
    for player in engine.players:
        entry = entries.get(player.seat)
        if entry is None:
            player.stack = 0
            player.has_left = True
            continue
        player.stack = entry["stack_before"]
        total += player.stack
    engine.session_initial_chips = total
    engine.hand_id = record["hand_id"] - 1
    active_seats = [entry["seat"] for entry in record["players"]]
    engine.button = _button_predecessor(active_seats, record["button_seat"], config.player_count)
    engine.start_hand()
    if engine.button != record["button_seat"]:
        raise GameStateError(f"重放失败：按钮应为 Seat {record['button_seat']}，实际 Seat {engine.button}")
    for entry in record["players"]:
        expected = " ".join(entry["hole_cards"])
        actual = " ".join(str(card) for card in engine.players[entry["seat"] - 1].hole_cards)
        if actual != expected:
            raise GameStateError(f"重放失败：Seat {entry['seat']} 底牌不一致（{actual} != {expected}）")
    for street in record["streets"]:
        for entry in street["actions"]:
            if engine.hand_over:
                raise GameStateError("重放失败：日志动作数超出引擎需要")
            action_type = ActionType(entry["type"])
            amount = entry["amount"] if action_type in {ActionType.BET, ActionType.RAISE, ActionType.ALLIN} else None
            engine.apply_action(entry["seat"], Action(entry["seat"], action_type, amount))
    if not engine.hand_over:
        raise GameStateError("重放失败：日志动作不足以完成该手")
    for entry in record["players"]:
        actual = engine.players[entry["seat"] - 1].stack
        if actual != entry["stack_after"]:
            raise GameStateError(
                f"重放失败：Seat {entry['seat']} 最终筹码应为 {entry['stack_after']}，实际 {actual}"
            )
    return engine
