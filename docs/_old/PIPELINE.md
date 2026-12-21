# 流水线（一页纸 · 已归档）

> **2026-11-06 起看 `docs/PIPELINE.md`。** 这份只剩历史价值：它还是"11 步、没有交稿复核"的时代。

一条命令：`python run_daily.py --date today`，从取数跑到成片，中间只有两处需要人。
（"谁读什么文件"看 `USED_FILES.md`，"为什么这么定"看 `TODO.md` 的铁律。）

| # | 步骤 | 谁做 | 失败会怎样 |
|---|---|---|---|
| 1 | 补齐当日日K、分K | `ensure_daily.py` | 后面全部没法做，直接停 |
| 2 | 画当日分K + 各层（含成交点、B/S） | `make_kline_minute.py` | 图错＝全片错 |
| 3 | 回放昨天定的单 | `trade/replay.py` | 账和画面会对不上 |
| 4 | 取主人当天成交（账本 → 第几根 K + 方向） | `master_from_ledger.py` | 主人段空着 |
| 5 | 收盘记账 + 账本自证（nav == 现金 + 持仓×收盘） | `ledger.py mark` | **硬失败**，不出片 |
| 6 | 组装事实 | `make_facts.py` | 她读到错数据 |
| 7 | **程序定单**（策略说了算） | `strategy/run_once.py` | fail-closed：今天不挂单 |
| 8 | 她出标题和台词 | `whale.py`（唯一 LLM 环节） | 段数/标题不合规会重跑三次 |
| 9 | 锁定计划（逐单过硬规则） | `ledger.py lock-plan` | 硬失败 |
| 10 | 台本 → 配音 → 时间轴 → 编译 → 质检 | `make_script` / `tts` / `timing` / `build_episode` / `check_episode` | 质检 C1–C11 任一条红就停 |
| 11 | 渲染 → BGM → 音轨自检 → 收进 `episodes/<date>/` | hyperframes CLI + `finalize.py` | 没有音轨＝硬失败 |

## 两条不等人的规矩

1. **单子由程序定，模型只负责解释。** 策略跑挂了就今天不挂单，绝不把模型随口写的单当计划。
2. **画面和台词同源。** 图上的净值、涨跌、挂单价，全部来自同一份事实；质检 C9/C10 就是查这个。

## 每天只有两处需要人

- 看一遍成片；
- 上传（投稿包就在 `episodes/<date>/`：成片 + 两张封面）。
