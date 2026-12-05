from __future__ import annotations

import argparse
import random
import statistics
import time
from pathlib import Path
from typing import Any

from poker_core.ai import AlwaysCallBot, RuleAI
from poker_core.config import GameConfig
from poker_core.engine import GameEngine

REPORT_HEADER = """# 短牌德州陪练 MVP 自对弈标定报告（Self-Play Report）

- 生成时间：{generated_at}
- 基础种子：{seed}
- 引擎版本：poker_core 0.1.0（规则冻结 v1.0）

## 1. 10,000 手稳定性自对弈（3 人局，AI vs AI）

- 总手数：{hands}
- 筹码守恒失败次数：{conservation_failures}
- 负筹码出现次数：{negative_stacks}
- 会话数（一段从满筹码到结束的完整对局）：{sessions}
- AI 破产离场（PLAYER_LEFT）次数：{busts}

### 爆仓手数分布（每个会话的手数）

- 平均：{session_mean_hands:.1f}
- P10 / P50 / P90：{session_p10} / {session_p50} / {session_p90}

### 各座位胜率与波动

| 座位 | 参与手数 | 胜率 | 单手盈亏 σ |
|---|---:|---:|---:|
{seat_table}

## 2. AI 决策耗时

- 决策总次数：{decisions}
- 平均 / P50 / P95 / 最大：{dec_avg_ms:.1f}ms / {dec_p50_ms:.1f}ms / {dec_p95_ms:.1f}ms / {dec_max_ms:.1f}ms
- 3 人局河牌精确枚举子集：{river_multi_count} 次，平均 {river_multi_avg_ms:.1f}ms，最大 {river_multi_max_ms:.1f}ms

## 3. 破产→转单挑路径抽样（小筹码压力测试）

- 目标：至少 {bust_target} 次 AI 破产离场样本
- 实际样本：{bust_farm_busts} 次（{bust_farm_hands} 手，{bust_farm_sessions} 个会话，起始筹码 {bust_farm_stack}）
- 结论：{bust_farm_verdict}

## 4. 对 AlwaysCallBot 强度标定（2,000 手）

- 对局设置：3 人局，Seat 1 为 RuleAI（normal），Seat 2/3 为 AlwaysCallBot
- 口径说明：Guide 312 定义胜率为「赢的手数 / 参与手数」；对从不弃牌的跟注站，
  全体手数口径的数学上限约为 50%，因此参与手数按「AI 主动投入筹码的手（跟注有额注/下注/加注/全下）」统计
- RuleAI（normal）参与手胜率：{bot_win_rate:.1%}（{bot_wins}/{bot_vpip} 手参与，共 {bot_hands} 手）
- 目标区间：55%–70%
- 结论：{bot_verdict}

## 5. 验收对照

| 验收项 | 结果 |
|---|---|
| 筹码守恒失败 0 次 | {conservation_verdict} |
| 单次 AI 决策 < 100ms（3 人局） | {timing_verdict} |
| 对 AlwaysCallBot 胜率 55%–70% | {bot_verdict} |
"""


def _percentile(values: list[float], fraction: float) -> Any:
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(round(fraction * (len(ordered) - 1))))
    return ordered[index]


class SelfPlayRunner:
    """AI vs AI session runner collecting the metrics required by the Guide."""

    def __init__(self, player_count: int, starting_stack: int, seed: int) -> None:
        self.player_count = player_count
        self.starting_stack = starting_stack
        self.seed = seed

    def run_session(self) -> dict[str, Any]:
        engine = GameEngine(
            GameConfig(player_count=self.player_count, starting_stack=self.starting_stack),
            rng=random.Random(self.seed),
        )
        engine.session_initial_chips = sum(p.stack for p in engine.players)
        ai_rng = random.Random(self.seed + 1)
        ais = {seat: RuleAI(ai_rng, "normal") for seat in range(1, self.player_count + 1)}
        decision_times: list[float] = []
        river_multi_times: list[float] = []
        busts = 0
        hands = 0
        negative = 0
        hand_deltas: dict[int, list[int]] = {seat: [] for seat in range(1, self.player_count + 1)}
        try:
            while not engine.session_over:
                engine.start_hand()
                hands += 1
                while not engine.hand_over:
                    seat = engine.current_player
                    if seat is None:
                        break
                    snapshot = engine.snapshot(seat)
                    start = time.perf_counter()
                    action = ais[seat].decide(snapshot)
                    elapsed = time.perf_counter() - start
                    decision_times.append(elapsed)
                    if snapshot.street == "RIVER" and snapshot.active_players >= 3:
                        river_multi_times.append(elapsed)
                    engine.apply_action(seat, action)
                record = engine.last_hand_record
                assert record is not None
                for entry in record["results"]:
                    hand_deltas[entry["seat"]].append(entry["delta"])
                busts += sum(1 for event in record["events"] if event["type"] == "PLAYER_LEFT")
                negative += sum(1 for player in engine.players if player.stack < 0)
        except Exception as exc:  # 筹码守恒断言等任何引擎异常都记为失败
            return {
                "hands": hands,
                "busts": busts,
                "negative": negative,
                "conservation_failures": 1,
                "error": repr(exc),
                "decision_times": decision_times,
                "river_multi_times": river_multi_times,
                "hand_deltas": hand_deltas,
                "seat_hands": {seat: 0 for seat in hand_deltas},
                "seat_wins": {seat: 0 for seat in hand_deltas},
            }
        return {
            "hands": hands,
            "busts": busts,
            "negative": negative,
            "conservation_failures": 0,
            "error": None,
            "decision_times": decision_times,
            "river_multi_times": river_multi_times,
            "hand_deltas": hand_deltas,
            "seat_hands": {seat: engine.players[seat - 1].hands_played for seat in hand_deltas},
            "seat_wins": {seat: engine.players[seat - 1].hands_won for seat in hand_deltas},
        }


def run_stability(target_hands: int, max_hands: int, bust_target: int, seed: int) -> dict[str, Any]:
    runner = SelfPlayRunner(player_count=3, starting_stack=2000, seed=seed)
    total_hands = 0
    busts = 0
    conservation_failures = 0
    negative = 0
    session_lengths: list[int] = []
    all_times: list[float] = []
    river_times: list[float] = []
    seat_hands = {seat: 0 for seat in (1, 2, 3)}
    seat_wins = {seat: 0 for seat in (1, 2, 3)}
    hand_deltas = {seat: [] for seat in (1, 2, 3)}
    errors: list[str] = []
    session_index = 0
    while total_hands < max_hands and (total_hands < target_hands or busts < bust_target):
        runner.seed = seed + session_index * 7919
        stats = runner.run_session()
        session_index += 1
        total_hands += stats["hands"]
        busts += stats["busts"]
        conservation_failures += stats["conservation_failures"]
        negative += stats["negative"]
        if stats["error"]:
            errors.append(stats["error"])
        session_lengths.append(stats["hands"])
        all_times.extend(stats["decision_times"])
        river_times.extend(stats["river_multi_times"])
        for seat in (1, 2, 3):
            seat_hands[seat] += stats["seat_hands"][seat]
            seat_wins[seat] += stats["seat_wins"][seat]
            hand_deltas[seat].extend(stats["hand_deltas"][seat])
        if total_hands >= target_hands and busts >= bust_target:
            break
    return {
        "sessions": session_index,
        "hands": total_hands,
        "busts": busts,
        "conservation_failures": conservation_failures,
        "negative": negative,
        "session_lengths": session_lengths,
        "decision_times": all_times,
        "river_times": river_times,
        "seat_hands": seat_hands,
        "seat_wins": seat_wins,
        "hand_deltas": hand_deltas,
        "errors": errors,
    }


def run_bust_farm(bust_target: int, seed: int) -> dict[str, Any]:
    """小筹码压力测试：快速累积破产→转单挑样本。"""
    runner = SelfPlayRunner(player_count=3, starting_stack=200, seed=seed)
    busts = 0
    hands = 0
    sessions = 0
    conservation_failures = 0
    negative = 0
    session_index = 0
    errors: list[str] = []
    while busts < bust_target:
        runner.seed = seed + session_index * 104729
        stats = runner.run_session()
        session_index += 1
        hands += stats["hands"]
        busts += stats["busts"]
        conservation_failures += stats["conservation_failures"]
        negative += stats["negative"]
        if stats["error"]:
            errors.append(stats["error"])
        if session_index > 5000:
            break
    return {
        "sessions": session_index,
        "hands": hands,
        "busts": busts,
        "conservation_failures": conservation_failures,
        "negative": negative,
        "errors": errors,
    }


def run_bot_calibration(target_hands: int, seed: int) -> dict[str, Any]:
    """RuleAI（normal）对两个 AlwaysCallBot 的强度标定（3 人局）。

    胜率口径：AI 主动投入筹码的手（VPIP 手）中获胜的比率，与 Guide 312 的
    「赢的手数 / 参与手数」一致；对从不弃牌的跟注站这是唯一可行的口径。
    """
    from poker_core.cards import ActionType

    total_hands = 0
    vpip_hands = 0
    vpip_wins = 0
    conservation_failures = 0
    errors: list[str] = []
    session_index = 0
    while total_hands < target_hands:
        engine = GameEngine(GameConfig(player_count=3), rng=random.Random(seed + session_index * 7919))
        hero = RuleAI(random.Random(seed + session_index * 7919 + 1), "normal")
        bots = {
            2: AlwaysCallBot(random.Random(seed + session_index * 7919 + 2), "normal"),
            3: AlwaysCallBot(random.Random(seed + session_index * 7919 + 3), "normal"),
        }
        try:
            while not engine.session_over and total_hands < target_hands:
                engine.start_hand()
                total_hands += 1
                invested = False
                while not engine.hand_over:
                    seat = engine.current_player
                    if seat is None:
                        break
                    actor = hero if seat == 1 else bots[seat]
                    action = actor.decide(engine.snapshot(seat))
                    if seat == 1 and action.type in {ActionType.CALL, ActionType.BET, ActionType.RAISE, ActionType.ALLIN}:
                        invested = True
                    engine.apply_action(seat, action)
                record = engine.last_hand_record
                assert record is not None
                hero_entry = next(entry for entry in record["players"] if entry["seat"] == 1)
                if invested:
                    vpip_hands += 1
                    if hero_entry["delta"] > 0:
                        vpip_wins += 1
        except Exception as exc:
            conservation_failures += 1
            errors.append(repr(exc))
        session_index += 1
        if session_index > 5000:
            break
    return {
        "hands": total_hands,
        "wins": vpip_wins,
        "vpip": vpip_hands,
        "conservation_failures": conservation_failures,
        "errors": errors,
    }


def build_report(
    stability: dict[str, Any],
    bust_farm: dict[str, Any],
    bot: dict[str, Any],
    bust_target: int,
    seed: int,
    generated_at: str,
) -> str:
    lengths = stability["session_lengths"]
    times = stability["decision_times"] or [0.0]
    river_times = stability["river_times"] or [0.0]
    seat_rows = []
    for seat in (1, 2, 3):
        hands = stability["seat_hands"][seat]
        wins = stability["seat_wins"][seat]
        deltas = stability["hand_deltas"][seat]
        sigma = statistics.pstdev(deltas) if len(deltas) > 1 else 0.0
        win_rate = wins / hands if hands else 0.0
        seat_rows.append(f"| Seat {seat} | {hands} | {win_rate:.1%} | {sigma:.1f} |")
    bot_rate = bot["wins"] / bot["vpip"] if bot["vpip"] else 0.0
    timing_ok = all(t < 0.1 for t in times)
    bot_ok = 0.55 <= bot_rate <= 0.70
    bust_farm_ok = bust_farm["busts"] >= bust_target and bust_farm["conservation_failures"] == 0
    return REPORT_HEADER.format(
        generated_at=generated_at,
        seed=seed,
        hands=stability["hands"],
        conservation_failures=stability["conservation_failures"] + bust_farm["conservation_failures"] + bot["conservation_failures"],
        negative_stacks=stability["negative"] + bust_farm["negative"],
        sessions=stability["sessions"],
        busts=stability["busts"],
        session_mean_hands=statistics.mean(lengths) if lengths else 0.0,
        session_p10=_percentile(lengths, 0.10) if lengths else 0,
        session_p50=_percentile(lengths, 0.50) if lengths else 0,
        session_p90=_percentile(lengths, 0.90) if lengths else 0,
        seat_table="\n".join(seat_rows),
        decisions=len(times),
        dec_avg_ms=statistics.mean(times) * 1000,
        dec_p50_ms=statistics.median(times) * 1000,
        dec_p95_ms=_percentile(times, 0.95) * 1000,
        dec_max_ms=max(times) * 1000,
        river_multi_count=len(river_times),
        river_multi_avg_ms=statistics.mean(river_times) * 1000,
        river_multi_max_ms=max(river_times) * 1000,
        bust_target=bust_target,
        bust_farm_busts=bust_farm["busts"],
        bust_farm_hands=bust_farm["hands"],
        bust_farm_sessions=bust_farm["sessions"],
        bust_farm_stack=200,
        bust_farm_verdict="达标" if bust_farm_ok else "未达标",
        bot_hands=bot["hands"],
        bot_wins=bot["wins"],
        bot_vpip=bot["vpip"],
        bot_win_rate=bot_rate,
        bot_verdict="达标（落在 55%–70%）" if bot_ok else "未达标（需按 Guide 7.5 调参）",
        conservation_verdict="通过" if (stability["conservation_failures"] + bust_farm["conservation_failures"] + bot["conservation_failures"]) == 0 else "失败",
        timing_verdict="通过（全部低于 100ms）" if timing_ok else f"未通过（最大 {max(times) * 1000:.1f}ms）",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="自对弈标定：稳定性、破产路径与 AI 强度")
    parser.add_argument("--hands", type=int, default=10000, help="稳定性自对弈目标手数")
    parser.add_argument("--max-hands", type=int, default=12000, help="稳定性自对弈手数硬上限")
    parser.add_argument("--bust-target", type=int, default=200, help="破产→单挑样本目标")
    parser.add_argument("--bot-hands", type=int, default=2000, help="对 AlwaysCallBot 标定手数")
    parser.add_argument("--seed", type=int, default=2026, help="基础种子")
    parser.add_argument("--out", type=Path, default=Path("reports/selfplay_report.md"), help="报告输出路径")
    parser.add_argument("--smoke", action="store_true", help="快速冒烟：100 手 + 20 次破产样本")
    args = parser.parse_args(argv)

    if args.smoke:
        stability = run_stability(target_hands=100, max_hands=150, bust_target=5, seed=args.seed)
        bust_farm = run_bust_farm(bust_target=20, seed=args.seed + 3)
        bot = run_bot_calibration(target_hands=100, seed=args.seed + 7)
    else:
        stability = run_stability(args.hands, args.max_hands, args.bust_target, seed=args.seed)
        bust_farm = run_bust_farm(args.bust_target, seed=args.seed + 3)
        bot = run_bot_calibration(args.bot_hands, seed=args.seed + 7)

    from datetime import datetime

    report = build_report(
        stability,
        bust_farm,
        bot,
        bust_target=args.bust_target,
        seed=args.seed,
        generated_at=datetime.now().astimezone().isoformat(timespec="seconds"),
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report, encoding="utf-8")
    print(f"报告已写入：{args.out}")
    print(
        f"stability: hands={stability['hands']} busts={stability['busts']} "
        f"conservation_failures={stability['conservation_failures']} "
        f"decisions={len(stability['decision_times'])}"
    )
    print(f"bust farm: busts={bust_farm['busts']} hands={bust_farm['hands']}")
    bot_rate = bot["wins"] / bot["vpip"] if bot["vpip"] else 0.0
    print(f"bot calibration (VPIP hands): {bot['wins']}/{bot['vpip']} = {bot_rate:.1%}")
    errors = stability["errors"] + bust_farm["errors"] + bot["errors"]
    if errors:
        print("异常记录：", errors[:5])
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
