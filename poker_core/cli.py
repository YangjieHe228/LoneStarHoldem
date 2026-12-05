from __future__ import annotations

import argparse
import random
import re
import sys
from pathlib import Path
from typing import Any, Callable

from poker_core.ai import RuleAI
from poker_core.cards import Action, ActionType
from poker_core.comment import PlayerActionContext, SessionContext, generate_comment
from poker_core.config import GameConfig
from poker_core.engine import GameEngine
from poker_core.errors import GameStateError, IllegalActionError
from poker_core.log import ActionLogger

PLAYER_SEAT = 1
PLAYER_NAMES = ["You", "AI-Tight", "AI-Rock"]

STREET_NAMES = {
    "PREFLOP": "翻牌前（Preflop）",
    "FLOP": "翻牌（Flop）",
    "TURN": "转牌（Turn）",
    "RIVER": "河牌（River）",
}
ACTION_NAMES = {
    "fold": "弃牌（Fold）",
    "check": "过牌（Check）",
    "call": "跟注（Call）",
    "bet": "下注（Bet）",
    "raise": "加注到（Raise to）",
    "allin": "全下（All-in）",
}

_SIMPLE_COMMANDS = {"f": "fold", "k": "check", "c": "call", "a": "allin", "q": "quit", "h": "help", "?": "help"}
_AMOUNT_COMMANDS = {"b": "bet", "r": "raise"}
_AMOUNT_PATTERN = re.compile(r"[0-9]+")

_HELP_TEXT = (
    "可用命令（Commands）：\n"
    "  f        弃牌（Fold）\n"
    "  k        过牌（Check）\n"
    "  c        跟注（Call）\n"
    "  b <金额>  下注（Bet），例如 b 40\n"
    "  r <金额>  加注到（Raise to），例如 r 120\n"
    "  a        全下（All-in）\n"
    "  q        退出（Quit），本手按弃牌处理\n"
    "  h / ?    帮助（Help）"
)


class CommandParseError(Exception):
    """Raised when console input cannot be parsed."""


def parse_command(raw: str) -> tuple[str, int | None]:
    tokens = raw.split()
    if not tokens:
        return ("reprompt", None)
    command = tokens[0].lower()
    if command in _SIMPLE_COMMANDS:
        if len(tokens) > 1:
            raise CommandParseError(f"{command} 不带金额参数，直接输入 {command}")
        return (_SIMPLE_COMMANDS[command], None)
    if command in _AMOUNT_COMMANDS:
        name = _AMOUNT_COMMANDS[command]
        if len(tokens) != 2:
            raise CommandParseError(f"{command} 需要一个正整数金额，例如 {command} 100")
        value = tokens[1]
        if _AMOUNT_PATTERN.fullmatch(value) is None or int(value) <= 0:
            raise CommandParseError(f"金额 {value!r} 必须是正整数，不支持小数、负数、中文数字或千分位")
        return (name, int(value))
    raise CommandParseError(f"未知命令 {tokens[0]!r}，输入 h 查看可用命令")


def load_config_file(path: Path) -> dict[str, str]:
    """Parse a flat ``key: value`` config file using only the standard library."""
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, _, raw_value = line.partition(":")
        values[key.strip()] = raw_value.strip()
    return values


def _parse_bool(raw: str) -> bool:
    lowered = raw.strip().lower()
    if lowered in {"1", "true", "yes", "y", "on"}:
        return True
    if lowered in {"0", "false", "no", "n", "off"}:
        return False
    raise ValueError(f"show_comment 需要布尔值，收到 {raw!r}")


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="poker", description="短牌德州单人陪练（Short-Deck Trainer）MVP")
    parser.add_argument("--players", type=int, choices=(2, 3), default=None, help="人数：2 或 3（默认 3）")
    parser.add_argument("--seed", type=int, default=None, help="随机种子（Seed，默认 0）")
    parser.add_argument("--hands", type=int, default=None, help="本场手数上限（默认不限）")
    parser.add_argument("--stack", type=int, default=None, help="起始筹码（Stack，默认 2000）")
    parser.add_argument("--ante", type=int, default=None, help="前注（Ante，默认 10）")
    parser.add_argument("--blind", type=int, default=None, help="按钮盲注（Button Blind，默认 10）")
    parser.add_argument("--difficulty", choices=("easy", "normal", "hard"), default=None, help="AI 难度（默认 normal）")
    parser.add_argument("--config", type=Path, default=None, help="配置文件路径（扁平 key: value，优先级低于命令行）")
    parser.add_argument("--log-dir", type=Path, default=Path("logs"), help="日志根目录（默认 logs）")
    parser.add_argument("--color", action="store_true", help="终端配色（当前版本暂未生效）")
    return parser


def _resolve_settings(args: argparse.Namespace, file_values: dict[str, str]) -> tuple[GameConfig, int, int | None]:
    def resolve(cli_value: Any, file_key: str, cast: Callable[[str], Any], default: Any) -> Any:
        if cli_value is not None:
            return cli_value
        if file_key in file_values:
            return cast(file_values[file_key])
        return default

    config = GameConfig(
        ante=resolve(args.ante, "ante", int, 10),
        button_blind=resolve(args.blind, "blind", int, 10),
        starting_stack=resolve(args.stack, "stack", int, 2000),
        player_count=resolve(args.players, "players", int, 3),
        ai_difficulty=resolve(args.difficulty, "difficulty", str, "normal"),
        show_comment=resolve(None, "show_comment", _parse_bool, True),
    )
    config.validate()
    seed = resolve(args.seed, "seed", int, 0)
    hands_limit = resolve(args.hands, "hands", int, None)
    if hands_limit is not None and hands_limit <= 0:
        raise ValueError("hands 必须为正整数")
    return config, seed, hands_limit


def _status_line(snap: Any) -> str:
    street = STREET_NAMES.get(snap.street, snap.street)
    return (
        f"[{street} | 底池（Pot）{snap.pot_total} | "
        f"需跟注（To Call）{snap.to_call} | 你的筹码（Stack）{snap.stack}]"
    )


# 各阶段在公共牌序列中新发牌的位置（短牌德州无翻牌前公共牌）
_STREET_SLICES = {"FLOP": (0, 3), "TURN": (3, 4), "RIVER": (4, 5)}


def _street_new_cards(street: str, board: tuple[Any, ...]) -> str:
    span = _STREET_SLICES.get(street)
    if span is None:
        return ""
    return " ".join(str(card) for card in board[span[0] : span[1]])


def _print_table_info(snap: Any, print_fn: Callable[..., None]) -> None:
    """玩家行动前集中展示桌况：当前阶段新牌、完整公共牌、自己的底牌。

    仅在翻牌/转牌/河牌阶段输出，与普通动作行、状态行区分开，
    避免阶段信息被长文本冲走后需要回看。
    """
    if snap.street not in _STREET_SLICES:
        return
    street = STREET_NAMES.get(snap.street, snap.street)
    hand_cards = " ".join(str(card) for card in snap.hole_cards)
    board_cards = " ".join(str(card) for card in snap.board)
    new_cards = _street_new_cards(snap.street, snap.board)
    print_fn(f"─── {street}：{new_cards} ───")
    print_fn(f"公共牌（Board）：{board_cards}")
    print_fn(f"我的手牌（My Hand）：{hand_cards}")


def _format_commands(snap: Any) -> str:
    parts: list[str] = []
    for action in snap.legal_actions:
        if action.type == ActionType.FOLD:
            parts.append("f 弃牌")
        elif action.type == ActionType.CHECK:
            parts.append("k 过牌")
        elif action.type == ActionType.CALL:
            parts.append(f"c 跟注 {action.amount}")
        elif action.type == ActionType.BET:
            parts.append(f"b 下注 ≥{action.amount}")
        elif action.type == ActionType.RAISE:
            parts.append(f"r 加注到 ≥{action.amount}")
        elif action.type == ActionType.ALLIN:
            parts.append(f"a 全下 {action.amount}")
    return " / ".join(parts)


def _describe_action(engine: GameEngine, event: dict[str, Any]) -> str:
    player = engine.players[event["seat"] - 1]
    label = ACTION_NAMES[event["type"]]
    pot = event["pot_after"]
    if event["type"] in {"call", "bet", "raise", "allin"}:
        return f"{player.name} {label} {event['amount']}，底池（Pot）{pot}"
    return f"{player.name} {label}，底池（Pot）{pot}"


def _print_events(events: list[dict[str, Any]], engine: GameEngine, print_fn: Callable[..., None]) -> None:
    for event in events:
        # 引擎的 ACTION 事件会把动作类型写入 "type" 键（覆盖事件名），
        # 因此动作行按 ACTION_NAMES 中的类型名识别。
        kind = event["type"]
        if kind in ACTION_NAMES:
            print_fn(_describe_action(engine, event))
        elif kind == "DEAL_BOARD":
            street = STREET_NAMES.get(event["street"], event["street"])
            new_cards = " ".join(event["cards"])
            if event["street"] in {"TURN", "RIVER"}:
                # 转牌/河牌阶段公告行同步给出完整公共牌
                board_cards = " ".join(str(card) for card in engine.board)
                print_fn(f"{street}：{new_cards} | 公共牌（Board）：{board_cards}")
            else:
                print_fn(f"{street}：{new_cards}")
        elif kind == "UNCALLED_RETURN":
            name = engine.players[event["seat"] - 1].name
            print_fn(f"未被跟注（Uncalled）的 {event['amount']} 退回给 {name}")
        # 其余事件（HAND_START/POST_ANTE 等）由专门版面输出，不逐条打印


def _print_hand_start(engine: GameEngine, print_fn: Callable[..., None]) -> None:
    player = engine.players[0]
    offset = (player.seat - engine.button) % len(engine.players)
    position = "按钮位（Button）" if offset == 0 else f"按钮位后第 {offset} 位（BTN+{offset}）"
    stacks = " | ".join(f"Seat {p.seat} {p.name} {p.stack}" for p in engine.players if p.in_hand)
    cards = " ".join(str(card) for card in player.hole_cards)
    print_fn(f"=== 第 {engine.hand_id} 手（Hand #{engine.hand_id}）| 按钮（Button）：Seat {engine.button} ===")
    print_fn(f"你的底牌（Hole Cards）：{cards} | 位置（Position）：{position}")
    print_fn(f"筹码（Stacks）：{stacks}")


def _print_hand_result(engine: GameEngine, print_fn: Callable[..., None]) -> None:
    record = engine.last_hand_record
    assert record is not None
    board = [card for street in ("FLOP", "TURN", "RIVER") for card in record["board"].get(street, [])]
    print_fn(f"--- 第 {record['hand_id']} 手结束（Hand Over）---")
    if board:
        print_fn(f"公共牌（Board）：{' '.join(board)}")
    results = {entry["seat"]: entry for entry in record["results"]}
    for entry in record["players"]:
        seat = entry["seat"]
        result = results.get(seat, {})
        rank = result.get("hand_rank")
        delta = entry["delta"]
        if entry["folded"]:
            print_fn(f"Seat {seat} {entry['name']}：弃牌（Fold），本手盈亏（Delta）{delta:+d}")
        elif rank:
            cards = " ".join(entry["hole_cards"])
            print_fn(f"Seat {seat} {entry['name']}：{cards} {rank['name_zh']}，本手盈亏（Delta）{delta:+d}")
        else:
            print_fn(f"Seat {seat} {entry['name']}：未摊牌（No Showdown），本手盈亏（Delta）{delta:+d}")
    for pot in record["pots"]:
        winners = "、".join(f"Seat {seat}" for seat in pot["winner_seats"])
        print_fn(f"底池（Pot）{pot['amount']} 由 {winners} 赢得，每人 {pot['share']}")


def _player_turn(
    engine: GameEngine,
    input_fn: Callable[..., str],
    print_fn: Callable[..., None],
    contexts: list[PlayerActionContext],
) -> bool:
    """Prompt the human player until a legal action is applied; True means quit."""
    snap = engine.snapshot(PLAYER_SEAT)
    _print_table_info(snap, print_fn)
    print_fn(_status_line(snap))
    print_fn(f"可用命令（Commands）：{_format_commands(snap)} | h 帮助（Help）| q 退出（Quit）")
    while True:
        raw = input_fn("> ")
        try:
            kind, amount = parse_command(raw)
        except CommandParseError as exc:
            print_fn(f"输入错误（Input Error）：{exc}")
            continue
        if kind == "reprompt":
            continue
        if kind == "help":
            print_fn(_HELP_TEXT)
            continue
        if kind == "quit":
            return True
        action = Action(PLAYER_SEAT, ActionType(kind), amount)
        try:
            events = engine.apply_action(PLAYER_SEAT, action)
        except IllegalActionError as exc:
            print_fn(f"规则错误（Illegal Action）：{exc}")
            continue
        contexts.append(
            PlayerActionContext(
                street=snap.street,
                position=snap.position,
                action_type=action.type.value,
                amount=action.amount,
                to_call_before=snap.to_call,
                pot_before=snap.pot_total,
                min_bet=snap.min_bet,
            )
        )
        _print_events(events, engine, print_fn)
        return False


def _ai_turn(engine: GameEngine, ai: RuleAI, print_fn: Callable[..., None]) -> None:
    seat = engine.current_player
    assert seat is not None
    action = ai.decide(engine.snapshot(seat))
    events = engine.apply_action(seat, action)
    if _is_empty_round(engine):
        # 空回合：终结弃牌与退回事件不逐条打印，由 run_session 压缩为单行结算
        return
    _print_events(events, engine, print_fn)


def _is_empty_round(engine: GameEngine) -> bool:
    """空回合判定：翻牌前结束、整手无主动下注/加注/全下、AI 全部弃牌、你获胜。

    你零决策（或仅免费过牌/被动跟注）却被弃牌终结的回合视为空回合，
    结算版面压缩为单行提示，避免节奏拖沓。
    """
    if not engine.hand_over or engine.board:
        return False
    if engine.players[PLAYER_SEAT - 1].folded:
        return False
    opponents = [p for p in engine.players if p.seat != PLAYER_SEAT]
    if not all(p.folded for p in opponents):
        return False
    return not any(action["type"] in {"bet", "raise", "allin"} for action in engine.action_history)


def _print_quick_fold(engine: GameEngine, print_fn: Callable[..., None]) -> None:
    """空回合单行结算：对象、行动、结果、盈亏、筹码。"""
    record = engine.last_hand_record
    assert record is not None
    you = next(entry for entry in record["players"] if entry["seat"] == PLAYER_SEAT)
    ai_names = "、".join(entry["name"] for entry in record["players"] if entry["seat"] != PLAYER_SEAT)
    pot = record["pots"][0]["amount"] if record["pots"] else 0
    print_fn(f"{ai_names} 翻牌前弃牌 | 你收下底池 {pot}（盈亏 {you['delta']:+d}）| 筹码 {engine.players[0].stack}")


def _play_hand(
    engine: GameEngine,
    ai_by_seat: dict[int, RuleAI],
    input_fn: Callable[..., str],
    print_fn: Callable[..., None],
) -> tuple[bool, list[PlayerActionContext]]:
    contexts: list[PlayerActionContext] = []
    quit_requested = False
    while not engine.hand_over:
        seat = engine.current_player
        if seat is None:
            break
        if seat == PLAYER_SEAT and not quit_requested:
            quit_requested = _player_turn(engine, input_fn, print_fn, contexts)
            if quit_requested and not engine.hand_over:
                events = engine.apply_action(PLAYER_SEAT, Action(PLAYER_SEAT, ActionType.FOLD))
                contexts.append(
                    PlayerActionContext(
                        street=engine.street.value,
                        position="QUIT",
                        action_type="fold",
                        amount=None,
                        to_call_before=0,
                        pot_before=engine.pot,
                        min_bet=engine.config.ante,
                    )
                )
                _print_events(events, engine, print_fn)
        elif seat != PLAYER_SEAT:
            _ai_turn(engine, ai_by_seat[seat], print_fn)
    return quit_requested, contexts


def run_session(
    config: GameConfig,
    seed: int,
    hands_limit: int | None = None,
    logger: ActionLogger | None = None,
    input_fn: Callable[..., str] = input,
    print_fn: Callable[..., None] = print,
) -> int:
    engine = GameEngine(config, rng=random.Random(seed))
    ai_rng = random.Random(seed + 1)
    ai_by_seat = {seat: RuleAI(ai_rng, config.ai_difficulty) for seat in range(2, config.player_count + 1)}
    session_folds = 0
    hands_completed = 0
    aborted = False

    print_fn(
        f"短牌德州陪练（Short-Deck Trainer）| {config.player_count} 人局 | "
        f"前注（Ante）{config.ante} | 按钮盲注（Button Blind）{config.button_blind} | "
        f"起始筹码（Stack）{config.starting_stack} | 难度（Difficulty）{config.ai_difficulty}"
    )
    print_fn(f"随机种子（Seed）：{seed}")
    if logger is not None and not logger.write_failed:
        print_fn(f"日志目录（Log Dir）：{logger.session_dir}")

    try:
        while not engine.session_over:
            if hands_limit is not None and hands_completed >= hands_limit:
                break
            try:
                engine.start_hand()
            except GameStateError:
                break
            _print_hand_start(engine, print_fn)
            quit_requested, contexts = _play_hand(engine, ai_by_seat, input_fn, print_fn)
            hands_completed += 1
            record = engine.last_hand_record
            assert record is not None
            if next(entry for entry in record["players"] if entry["seat"] == PLAYER_SEAT)["folded"]:
                session_folds += 1
            if _is_empty_round(engine):
                _print_quick_fold(engine, print_fn)
            else:
                _print_hand_result(engine, print_fn)
                if config.show_comment:
                    comment = generate_comment(
                        record, contexts, SessionContext(engine.players[0].hands_played, session_folds)
                    )
                    print_fn(comment)
            if logger is not None:
                logger.write_hand(record)
            if quit_requested:
                aborted = True
                break
    except (KeyboardInterrupt, EOFError):
        aborted = True
        print_fn("检测到退出信号，写入 SESSION_ABORTED……")

    summary = engine.session_summary()
    summary["aborted"] = aborted
    print_fn("=== 本场小结（Session Summary）===")
    print_fn(
        f"手数（Hands）：{summary['hands']} | 盈亏（Profit）：{summary['profit']:+d} | "
        f"胜率（Win Rate）：{summary['win_rate']:.0%} | 最大单手下行（Max Downswing）：{summary['max_downswing']}"
    )
    if aborted:
        print_fn("本场含未完成手牌（Unfinished Hands）。")
    if logger is not None:
        path = logger.finalize(summary, aborted=aborted)
        if path is not None:
            print_fn(f"日志（Log）：{path / 'hands.jsonl'}")
        elif logger.write_failed:
            print_fn("日志写盘失败（Log Write Failed），牌局未受影响。")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_arg_parser()
    args = parser.parse_args(argv)
    try:
        file_values = load_config_file(args.config) if args.config else {}
        config, seed, hands_limit = _resolve_settings(args, file_values)
    except (OSError, ValueError) as exc:
        print(f"配置错误（Config Error）：{exc}", file=sys.stderr)
        return 2
    logger = ActionLogger(args.log_dir, config, seed, PLAYER_NAMES[: config.player_count])
    return run_session(config, seed, hands_limit, logger=logger)


if __name__ == "__main__":
    sys.exit(main())
