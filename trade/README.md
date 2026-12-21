# 账户账本

这个目录只负责**把不可违反的约束变成代码**，以及**记住她做过什么**。
交易风格是她自己定的，写在她自己的程序里（`strategy/current.py`），我们只记录和执行。

## 护栏（硬规则，代码强制，她不能改）

| # | 规则 | 实现位置 |
|---|---|---|
| 1 | **只做科创 50**（588000），其他标的拒单 | `ledger.check_order` |
| 2 | **T+1**：当日累计卖出 ≤ 昨日收盘持仓 | `ledger.check_order` |
| 3 | **现金与整数手**：买单不超过可用现金，手数必须是整数 | `ledger.check_order` |
| 4 | **更优价成交**：买单 `min(挂单价, 该根开盘价)`、卖单 `max(...)`；不额外扣滑点；**影线触及即成交** | `replay.replay` |
| 5 | **佣金**万分之 0.5，单笔最低 0.1 元，买卖都收；ETF 无印花税 | `ledger.execute` |

> 规则 4 以前写的是"成交价 = 挂单价"。账上是**更优价**：挂在 1.230、市场开在 1.216，
> 成交就是 1.216——限价单跳空时按开盘价成交，这是限价单的定义，不是我们让的滑点。

## 风格（她自己定的，现在写在程序里）

这里原来管三个数：单日净变动 15% / 单笔 5% 净值 / 每天 3 张单。
**2026-11-05 起全部作废**——`rules.json` 里置 `null`，由 `strategy/current.py` 用代码表达
（可回测、可改、改完自动记 `strategy/changelog.md`）。

账本不再过问这件事，只留三条不是她能改的：**现金、T+1、整数手**。
改策略走 `strategy/edit.py`（版本 + diff + 回测 + 沙箱校验，全自动），而不是改 JSON。

### 断粮兜底（2026-11-06 定的硬规则）

现金 < 2 元时，策略**直接返回一张「跌停价卖一手」**，压过止盈、买入一切逻辑：

```
科创板 ETF 涨跌幅限制是 20%（不是 10%，588000 自己就涨超 10% 过）
跌停价 = 昨收 × 0.8 → 挂那儿基本必定成交 → 钱到账够撑很久
```

这时候不该再试错、不该再等位置——先活着。卖不出（无 T+1 可卖手数）就返回空单。

`engine.PRICE_BAND`（±20%）给 1e-9 容差：跌停价正好是 -20%，浮点会算出
`-20.000000000000004%`，没这点余量，合法跌停单会被判成"离现价太远"。

### 每天的开销

| 日子 | 扣多少 |
|---|---|
| 交易日 | **1.00 元** |
| 非交易日 | **0.50 元** |

**按自然日补扣**（2026-11-09 定的）：`newday` 会从**上次扣费日的次日**逐日算到今天，
跨过的周末一天一天补上。为什么不能"只扣今天"——`run_daily` 周末被交易日阀门挡住不跑，
扣费就不会发生，`costs_paid` 永远落后于日历；周一那次 `newday` 必须一口气把周六周日补上。

`ledger.is_trading_day()` 用日 K 缓存判断（**不维护节假日表**——调休、临时休市都跟得上），
`ledger_view.token_expenses` 也按同样的口径逐日列出，金额区分 1 / 0.5，和账本实际扣的对得上。

## 命令

```bash
# 开盘
python ledger.py newday --date 2026-11-04
python ledger.py status

# 手工下单（一般不直接用，走 replay 回放）
python ledger.py order --side buy --lots 4 --price 1.198 --time 09:40 --dry-run

# 逐分钟回放她的挂单
python replay.py --date 2026-11-03 --plan plans/2026-11-03.json \
                 --bars ../video/data/588000_m1_2026-11-03.json

# 收盘
python ledger.py mark --close 1.215

# 导出她读的六张表（run_daily 在 whale 之前跑它）
python ledger_view.py

# 刷新人话版记忆
python journal.py
```

## 文件

| 文件 | 作用 |
|---|---|
| `ledger.py` | 硬规则 + 记账 + 计划 sha256 锁定 |
| `replay.py` | 逐分钟回放撮合，硬约束逐条拦 |
| `matching.py` | 成交一一配到挂单（run_daily / make_script / ledger_view 共用） |
| `ledger_view.py` | 导出 `ledger_view.json`——**她每天读到的那六张表** |
| `journal.py` | 生成 `journal.md`——给她看的人话版（**不再注入**，注入的是上面那份 JSON） |
| `rules.json` | 硬规则；三个风格参数已作废（`null`） |
| `account.json` | 现金 / 手数 / 净值 / 交易日 / 昨仓 / 今日已卖 / 平均成本 |
| `style.json` | 她当初立法的原始输出（含 `why`），留作历史 |
| `fills.jsonl` | 逐笔成交（`order_price` 是挂单价，`fill_price` 是成交价，差在更优价） |
| `plans/<date>.json` | 当日挂单 + sha256（锁定后不可改） |

## `ledger_view.json` 是她每天读到的账

`whale.py --memory trade/ledger_view.json` 每次调用都带上它。所以：

- 里面**不能出现操作层字样**（模拟、系统、规则引擎……）
- 字段名必须和 `PROMPT_SCRIPT` 的「二、真值优先级」那张表一致——
  她在台词里会直接说 `prev_session_orders`、`fills_today` 这些格子
- **必须在 whale 之前生成**（`run_daily` 第 12 步）：她要照抄明天的单，也要读今天的成交

`journal.md` 是人话版（现在什么样、最近成交、最近几天定了什么），留给人看，
不注入她的上下文——两份都塞进去，她会把账算两遍。

会话可以随时重置，她不丢东西——因为账在文件里，不在上下文里。
