from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from poker_core.cli import CommandParseError, parse_command


@pytest.mark.parametrize("raw", ["", "   "])
def test_empty_input_is_a_reprompt(raw: str) -> None:
    assert parse_command(raw) == ("reprompt", None)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("f", ("fold", None)), ("k", ("check", None)), ("c", ("call", None)), ("a", ("allin", None)), ("r 120", ("raise", 120)), ("b 100", ("bet", 100)), ("q", ("quit", None))],
)
def test_valid_command_syntax(raw: str, expected: tuple[str, int | None]) -> None:
    assert parse_command(raw) == expected


@pytest.mark.parametrize("raw", ["rais", "r 1.5", "r -2", "r 1,000", "r 一百", "b", "r abc"])
def test_bad_commands_have_specific_parse_errors(raw: str) -> None:
    with pytest.raises(CommandParseError):
        parse_command(raw)


# ---------------------------------------------------------------------------
# 端到端测试


class OutputCapture:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def __call__(self, text: str = "") -> None:
        self.lines.append(str(text))

    def joined(self) -> str:
        return "\n".join(self.lines)


def _scripted(lines: list[str]):
    iterator = iter(lines)

    def input_fn(prompt: str = "") -> str:
        try:
            return next(iterator)
        except StopIteration as exc:
            raise EOFError from exc

    return input_fn


def _cycler(commands: list[str]):
    state = {"index": 0}

    def input_fn(prompt: str = "") -> str:
        value = commands[state["index"] % len(commands)]
        state["index"] += 1
        return value

    return input_fn


def test_end_to_end_heads_up_single_hand_allin(tmp_path: Path) -> None:
    from poker_core.cli import run_session
    from poker_core.config import GameConfig
    from poker_core.log import ActionLogger

    out = OutputCapture()
    logger = ActionLogger(tmp_path, GameConfig(player_count=2), seed=3, player_names=["You", "AI-Tight"])
    code = run_session(GameConfig(player_count=2), seed=3, hands_limit=1, logger=logger, input_fn=_scripted(["a"]), print_fn=out)
    assert code == 0
    text = out.joined()
    assert "第 1 手（Hand #1）" in text
    assert "全下（All-in）" in text
    assert "本场小结（Session Summary）" in text
    assert "无特别可点评之处" in text
    assert logger.hands_written == 1


def test_empty_round_compressed_to_single_line(tmp_path: Path) -> None:
    """AI 翻牌前弃牌终结的空回合压缩为单行结算，无 Hand Over 块与点评。"""
    from poker_core.cli import run_session
    from poker_core.config import GameConfig
    from poker_core.log import ActionLogger

    out = OutputCapture()
    logger = ActionLogger(tmp_path, GameConfig(player_count=2), seed=42, player_names=["You", "AI-Tight"])
    code = run_session(GameConfig(player_count=2), seed=42, hands_limit=1, logger=logger, input_fn=_scripted(["a"]), print_fn=out)
    assert code == 0
    quick = [line for line in out.lines if "翻牌前弃牌 |" in line]
    assert quick, "缺少空回合单行提示"
    assert "你收下底池 20（盈亏 +10）| 筹码 2010" in quick[0]
    text = out.joined()
    assert "Hand Over" not in text
    assert "无特别可点评之处" not in text
    assert "未摊牌" not in text
    assert logger.hands_written == 1  # 日志仍完整记录


def test_raise_then_fold_keeps_full_settlement() -> None:
    """你主动加注后 AI 弃牌的手不是空回合，保留完整结算版面。"""
    from poker_core.cli import run_session
    from poker_core.config import GameConfig

    out = OutputCapture()
    inputs = ["r 40", "c", "k", "c", "k", "c", "k"]
    code = run_session(GameConfig(player_count=2), seed=12, hands_limit=1, input_fn=_scripted(inputs), print_fn=out)
    assert code == 0
    text = out.joined()
    assert "加注到（Raise to） 40" in text
    assert "Hand Over" in text
    assert "翻牌前弃牌 |" not in text


def test_human_fold_hands_keep_full_settlement() -> None:
    """你翻牌前弃牌的手不是空回合，保留完整结算版面。"""
    from poker_core.cli import run_session
    from poker_core.config import GameConfig

    out = OutputCapture()
    code = run_session(GameConfig(player_count=2), seed=3, hands_limit=2, input_fn=_cycler(["f"]), print_fn=out)
    assert code == 0
    text = out.joined()
    assert "Hand Over" in text
    assert "翻牌前弃牌 |" not in text


def test_end_to_end_three_players_full_hand(tmp_path: Path) -> None:
    from poker_core.cli import run_session
    from poker_core.config import GameConfig

    out = OutputCapture()
    inputs = ["k", "c"] * 12
    code = run_session(GameConfig(player_count=3), seed=99, hands_limit=1, input_fn=_scripted(inputs), print_fn=out)
    assert code == 0
    text = out.joined()
    assert "翻牌（Flop）" in text
    assert "转牌（Turn）" in text
    assert "河牌（River）" in text
    assert "Hand Over" in text
    assert "本手（Hand）" in text


def test_postflop_table_info_block_before_status_line() -> None:
    """翻牌/转牌/河牌阶段，玩家每次行动前都应显示桌况块，且紧贴状态行。"""
    from poker_core.cli import run_session
    from poker_core.config import GameConfig

    out = OutputCapture()
    inputs = ["k", "c"] * 12
    code = run_session(GameConfig(player_count=3), seed=99, hands_limit=1, input_fn=_scripted(inputs), print_fn=out)
    assert code == 0
    expected_cards = {"FLOP": 3, "TURN": 4, "RIVER": 5}
    street_zh = {"FLOP": "翻牌（Flop）", "TURN": "转牌（Turn）", "RIVER": "河牌（River）"}
    for street, board_count in expected_cards.items():
        headers = [i for i, line in enumerate(out.lines) if line.startswith(f"─── {street_zh[street]}：")]
        assert headers, f"缺少 {street_zh[street]} 桌况块"
        i = headers[0]
        board_line = out.lines[i + 1]
        hand_line = out.lines[i + 2]
        status_line = out.lines[i + 3]
        assert board_line.startswith("公共牌（Board）：")
        assert len(board_line.split("：", 1)[1].split()) == board_count, f"{street_zh[street]} 公共牌数量不符"
        assert hand_line.startswith("我的手牌（My Hand）：")
        assert len(hand_line.split("：", 1)[1].split()) == 2, "手牌应为 2 张"
        assert status_line.startswith(f"[{street_zh[street]} "), "桌况块应紧贴状态行"


def test_turn_and_river_announce_lines_show_full_board() -> None:
    """转牌/河牌发牌公告行应附带完整公共牌。"""
    from poker_core.cli import run_session
    from poker_core.config import GameConfig

    out = OutputCapture()
    inputs = ["k", "c"] * 12
    code = run_session(GameConfig(player_count=3), seed=99, hands_limit=1, input_fn=_scripted(inputs), print_fn=out)
    assert code == 0
    for street_zh, count in (("转牌（Turn）", 4), ("河牌（River）", 5)):
        announce = [
            line
            for line in out.lines
            if line.startswith(f"{street_zh}：") and "公共牌（Board）：" in line
        ]
        assert announce, f"{street_zh} 公告行缺少完整公共牌"
        board_part = announce[0].split("公共牌（Board）：", 1)[1]
        assert len(board_part.split()) == count


def test_preflop_turns_do_not_show_table_info_block() -> None:
    """翻牌前阶段保持原状，不输出桌况块。"""
    from poker_core.cli import run_session
    from poker_core.config import GameConfig

    out = OutputCapture()
    code = run_session(GameConfig(player_count=2), seed=42, hands_limit=1, input_fn=_scripted(["a"]), print_fn=out)
    assert code == 0
    assert not any(line.startswith("─── 翻牌前（Preflop）") for line in out.lines)


def test_end_to_end_twenty_consecutive_hands() -> None:
    from poker_core.cli import run_session
    from poker_core.config import GameConfig

    out = OutputCapture()
    code = run_session(GameConfig(player_count=3), seed=1, hands_limit=20, input_fn=_cycler(["f"]), print_fn=out)
    assert code == 0
    text = out.joined()
    assert "第 20 手（Hand #20）" in text
    assert "手数（Hands）：20" in text


def test_quit_marks_session_unfinished(tmp_path: Path) -> None:
    from poker_core.cli import run_session
    from poker_core.config import GameConfig
    from poker_core.log import ActionLogger

    out = OutputCapture()
    logger = ActionLogger(tmp_path, GameConfig(player_count=2), seed=3, player_names=["You", "AI-Tight"])
    code = run_session(GameConfig(player_count=2), seed=3, hands_limit=5, logger=logger, input_fn=_scripted(["q"]), print_fn=out)
    assert code == 0
    text = out.joined()
    assert "未完成手牌（Unfinished Hands）" in text
    assert "弃牌（Fold）" in text


def test_eof_aborts_session_gracefully(tmp_path: Path) -> None:
    from poker_core.cli import run_session
    from poker_core.config import GameConfig
    from poker_core.log import ActionLogger

    out = OutputCapture()
    logger = ActionLogger(tmp_path, GameConfig(player_count=2), seed=8, player_names=["You", "AI-Tight"])
    code = run_session(GameConfig(player_count=2), seed=8, logger=logger, input_fn=_scripted(["k", "c"]), print_fn=out)
    assert code == 0
    text = out.joined()
    assert "SESSION_ABORTED" in text
    path = logger.finalize({"hands": 0}, aborted=True)
    assert path is not None


def test_bad_inputs_do_not_crash_session() -> None:
    from poker_core.cli import run_session
    from poker_core.config import GameConfig

    out = OutputCapture()
    inputs = ["xyz", "r 1.5", "b", "r -2", "k", "k", "f"]
    code = run_session(GameConfig(player_count=3), seed=99, hands_limit=1, input_fn=_scripted(inputs), print_fn=out)
    assert code == 0
    text = out.joined()
    assert "未知命令" in text
    assert "输入错误（Input Error）" in text
    assert "规则错误（Illegal Action）" in text


def test_same_seed_same_inputs_produce_same_result() -> None:
    from poker_core.cli import run_session
    from poker_core.config import GameConfig

    results = []
    for _ in range(2):
        out = OutputCapture()
        run_session(GameConfig(player_count=2), seed=123, hands_limit=3, input_fn=_cycler(["k", "c", "f"]), print_fn=out)
        summary_line = next(line for line in out.lines if "手数（Hands）" in line)
        results.append(summary_line)
    assert results[0] == results[1]


def test_config_file_priority_cli_overrides_file(tmp_path: Path) -> None:
    from poker_core.cli import _build_arg_parser, _resolve_settings, load_config_file

    config_file = tmp_path / "config.yaml"
    config_file.write_text("ante: 25\nblind: 15\nstack: 3000\nplayers: 2\nseed: 5\n", encoding="utf-8")
    file_values = load_config_file(config_file)
    args = _build_arg_parser().parse_args(["--ante", "30", "--seed", "9"])
    config, seed, hands_limit = _resolve_settings(args, file_values)
    assert config.ante == 30  # 命令行优先
    assert config.button_blind == 15  # 文件值生效
    assert config.starting_stack == 3000
    assert config.player_count == 2
    assert seed == 9


def test_main_rejects_invalid_config(tmp_path: Path) -> None:
    from poker_core.cli import main

    config_file = tmp_path / "bad.yaml"
    config_file.write_text("ante: -1\n", encoding="utf-8")
    code = main(["--config", str(config_file), "--log-dir", str(tmp_path / "logs")])
    assert code == 2


def test_main_with_config_file_runs_one_hand(tmp_path: Path) -> None:
    from poker_core.cli import main

    config_file = tmp_path / "config.yaml"
    config_file.write_text("players: 2\nhands: 1\n", encoding="utf-8")
    code = main(["--config", str(config_file), "--seed", "42", "--log-dir", str(tmp_path / "logs")])
    assert code == 0
    assert (tmp_path / "logs").exists()


def test_module_entry_point(tmp_path: Path) -> None:
    project_root = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [sys.executable, "-m", "poker_core.cli", "--players", "2", "--seed", "42", "--hands", "1", "--log-dir", str(tmp_path)],
        input="a\n",
        text=True,
        capture_output=True,
        cwd=project_root,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    assert "本场小结（Session Summary）" in proc.stdout


def test_console_script_entry_point(tmp_path: Path) -> None:
    project_root = Path(__file__).resolve().parents[1]
    poker_script = project_root / ".venv" / "bin" / "poker"
    if not poker_script.exists():
        pytest.skip("console script poker 未安装")
    proc = subprocess.run(
        [str(poker_script), "--players", "2", "--seed", "42", "--hands", "1", "--log-dir", str(tmp_path)],
        input="a\n",
        text=True,
        capture_output=True,
        cwd=project_root,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    assert "随机种子（Seed）：42" in proc.stdout
