# LoneStarHoldem

[![CI](https://github.com/YangjieHe228/LoneStarHoldem/actions/workflows/ci.yml/badge.svg)](https://github.com/YangjieHe228/LoneStarHoldem/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-%3E%3D3.11-blue)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

[English](README.md) | 简体中文

本地单人短牌德州扑克（Short-Deck / 6+ Hold'em）陪练与核心引擎：1 名玩家对 1～2 个本地规则 AI，纯文本终端（CLI）交互。

项目以**规则严谨与可验证性**为第一优先级，运行时**零第三方依赖**（仅需 Python ≥ 3.11，开发测试仅依赖 `pytest`）。

---

## 核心特性

- **严谨的短牌引擎**：36 张短牌（6～A，去 2～5），完整 9 类牌型判定（同花顺 > 四条 > 同花 > 葫芦 > 顺子 > 三条 > 两对 > 一对 > 高牌，支持 `A-6-7-8-9` 顺子），覆盖前注、按钮盲注、边池拆分、未跟注退回与全流程整数筹码守恒断言。
- **完全可复现与日志重演**：外部注入随机种子（Seed），相同种子 + 相同操作序列产出完全一致的牌局；每场对局自动记录结构化 `meta.json` 与 `hands.jsonl`，支持通过 `poker_core.log.replay_hand` 完整重放并核验筹码结果。
- **本地规则 AI 与三档难度**：支持 `easy` / `normal` / `hard` 难度，结合蒙特卡洛胜率估算与位置/底池规则做决策，不依赖网络或外部大模型。
- **专注牌局的终端体验**：
  - 翻牌后各阶段行动时，自动集中展示新发公共牌、完整公共牌与你的手牌，无需翻阅历史输出。
  - **空回合自动压缩**：翻牌前无任何主动下注/加注/全下且由 AI 弃牌结束的手，自动折叠为单行结算提示，加快练习节奏（完整日志照常记录）。
- **每手中文点评**：结算后输出模板化复盘提示（离线运行），覆盖位置失误、赔率失误、过度弃牌与尺度异常四类常见偏差。
- **充分测试与万手标定**：内置 109 项自动化测试，并通过 12,000+ 手自对弈稳定性与破产路径压测（筹码守恒失败 0 次）。

---

## 快速开始

### 安装

```bash
git clone https://github.com/YangjieHe228/LoneStarHoldem.git
cd LoneStarHoldem
python -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

### 运行

```bash
# 默认配置：3 人局，前注 10，按钮盲注 10，起始筹码 2000，种子 0
.venv/bin/poker

# 两人单挑，固定种子，只打 1 手
.venv/bin/poker --players 2 --seed 42 --hands 1

# 等效的模块方式运行
.venv/bin/python -m poker_core.cli --players 2 --seed 42 --hands 1
```

启动时会打印生效配置与随机种子（Seed）。

### macOS 一键启动

仓库根目录提供 [`launch.command`](launch.command)，在 macOS 上完成虚拟环境安装后，可直接双击（或为其创建桌面快捷方式）在新终端窗口中启动游戏。

---

## 对局命令

| 命令 | 含义 |
|---|---|
| `f` | 弃牌（Fold） |
| `k` | 过牌（Check） |
| `c` | 跟注（Call） |
| `b <金额>` | 下注（Bet），正整数，例如 `b 40` |
| `r <金额>` | 加注到（Raise to），本街目标总额，例如 `r 120` |
| `a` | 全下（All-in） |
| `q` | 退出（Quit），本手按弃牌处理 |
| `h` / `?` | 查看帮助（Help） |

空行、小数、负数、缺金额或未知命令均会给出明确提示并重新等待输入。

---

## 配置项

| 配置 | 默认值 | 命令行参数 | 配置文件键 |
|---|---:|---|---|
| 人数 | 3 | `--players 2\|3` | `players` |
| 前注（Ante） | 10 | `--ante` | `ante` |
| 按钮盲注（Button Blind） | 10 | `--blind` | `blind` |
| 起始筹码 | 2000 | `--stack` | `stack` |
| AI 难度 | `normal`（`easy` / `normal` / `hard`） | `--difficulty` | `difficulty` |
| 随机种子 | 0 | `--seed` | `seed` |
| 手数上限 | 不限 | `--hands` | `hands` |
| 日志目录 | `logs` | `--log-dir` | — |
| 每手点评 | 开启 | — | `show_comment` |

- 优先级：**命令行参数 > 配置文件（`--config` 指定，扁平 `key: value` 格式）> 内置默认值**。
- `--color` 参数已预留，当前版本暂未生效。

---

## 日志与重演

每场会话默认写入 `logs/session_<YYYYMMDD_HHMMSS>_seed<seed>/`（已加入 `.gitignore`，不会提交到仓库）：

- `meta.json`：对局配置、参与者、种子、会话汇总、起止时间与中止标记（`SESSION_ABORTED`）。
- `hands.jsonl`：每手一行 UTF-8 JSON，记录 `schema_version / hand_id / session_id / seed / deck_order / players / board / streets / pots / results / events`。

利用记录的 `deck_order` 与动作序列，可调用 `poker_core.log.replay_hand` 完整重演任意一手牌并校验最终筹码一致性。若日志写盘失败，程序仅输出 `WARNING`，不会中断当前牌局。

---

## 测试与自对弈标定

### 运行测试

```bash
# 完整测试套件（109 项，含评估器穷举、随机状态压测、AI 决策、日志重放与 CLI 端到端）
.venv/bin/python -m pytest

# 1 手快速冒烟测试
echo a | .venv/bin/poker --players 2 --seed 42 --hands 1 --log-dir /tmp/poker_smoke
```

> 说明：`pyproject.toml` 配置了 `--basetemp=.pytest_tmp`，用于在受限临时目录环境下保持 `pytest` 稳定运行。

### 自对弈稳定性与强度标定

```bash
# 完整标定：10,000+ 手稳定性 + ≥200 次破产路径 + 2,000 手强度标定（约 30 分钟）
.venv/bin/python scripts/selfplay.py

# 轻量冒烟标定（约 2 分钟）
.venv/bin/python scripts/selfplay.py --smoke --out /tmp/selfplay_smoke.md
```

最新一次完整标定结果保存在 [`reports/selfplay_report.md`](reports/selfplay_report.md)：
- **稳定性**：3 人局自对弈 12,048 手，筹码守恒失败 **0 次**，负筹码 **0 次**。
- **破产转单挑压测**：小筹码测试覆盖 200 次 AI 破产离场路径，全部通过。
- **AI 强度标定**：3 人局对 `AlwaysCallBot`（2,000 手），`RuleAI (normal)` 主动参与手（VPIP）胜率 **59.9%**（目标区间 55%–70%）。
- **决策耗时**：稳态下 3 人局单次决策平均 15.0ms，关闭 GC 复测最大 93.1ms。

关于规则边界裁定（如单挑按钮盲注、葫芦大于顺子、VPIP 标定口径）的完整记录，请参阅 [`OPEN_QUESTIONS.md`](OPEN_QUESTIONS.md)。

---

## 路线图（Roadmap）

项目处于持续更新中，后续计划重点推进以下方向：

- [ ] **更智能的 AI 与更深度的复盘点评**：补全听牌类型识别与隐含赔率分析，丰富 AI 风格与策略层次。
- [ ] **图形化界面（GUI）**：在保留核心引擎 `poker_core` 独立性的基础上，推出 Web 或 Tauri 桌面端可视化牌桌。
- [ ] **战绩统计与牌局回放工具**：基于现有 `hands.jsonl` 日志，提供长期数据统计（VPIP/PFR/位置盈亏等）与可视化逐步回放。

---

## 已知限制

- 当前版本（`v0.1.0`）为纯本地 CLI 工具，不含联网、账号或数据库功能。
- 赔率失误点评目前采用基于实际底池赔率的保守模板，暂未识别听牌组合与隐含赔率。
- 进程首次进行翻牌后 AI 决策时，因评估器缓存冷启动会有约 1～1.5 秒初始化耗时；后续稳态决策不受影响。
- 按 `q` 退出时当前手按弃牌结算并在会话小结中标注；`Ctrl+C` / `Ctrl+D` 会写入 `SESSION_ABORTED` 后优雅退出，已完成手牌日志不丢失。
- 两人单挑保留按钮盲注，起始底池为 30（详见 [`OPEN_QUESTIONS.md`](OPEN_QUESTIONS.md)）。

---

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。
