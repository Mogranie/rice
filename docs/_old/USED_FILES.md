# 哪些文件是"活的"

> 2026-11-05。这张表回答一个问题：**改哪个文件会改变片子，改哪个只是在改我们的笔记。**
> 判断方法：文件名有没有出现在代码里；有，再看它是在哪条链上被读。

---

## 一、真正"喂给她"的只有五样

`whale.py` 每次调用拼出来的 prompt，只由这几样组成（顺序即拼接顺序）：

| 来源 | 文件 | 怎么读 | 她看到的是 |
|---|---|---|---|
| 角色层 | `docs/PROMPT_SCRIPT.md` | **只取 `role:begin` 与 `role:end` 之间那段** | 她是谁、怎么说、怎么挂单、moods、片尾 |
| 表情 | `docs/EMOTIONS.md` | 整份 | 十几张脸的定义 |
| 文字规矩 | `trade/my_rules.md` | 整份 | 她自己写、自己改的交易规矩 |
| 记忆 | `trade/journal.md` | 整份 | 账、全部成交、策略修改史、最近五天 |
| 当天事实 | `video/data/facts_<date>.json` | 整份塞进占位符 | 账户、成交、盘面、`master` 那句 |

**除这五样，她什么都看不到。** 没有文件名、没有目录、没有其它文档。

### 一个必须说清的误会

`PROMPT_SCRIPT.md` **是半份材料**：

- `role:begin` ~ `role:end`（**4,484 字**，占整份 46%）= **真的发出去**；
- 标记之外的（流程说明、段序表、facts 契约、质检口径……）= **只给我们看**。

她那边的"记忆"只有 `journal.md`，不是整份项目。

### 其它几份"只对某一次调用"的角色层

| 文件 | 谁在用 | 干什么 |
|---|---|---|
| `docs/PROMPT_TITLE.md` | `make_title.py` | 只换标题，不动台词 |
| `docs/PROMPT_STRATEGY.md` | `strategy/edit.py` | 让她改自己的策略程序 |
| `docs/PROMPT_REVIEW.md` | `strategy/edit.py --review` | 让她读回自己的代码并确认 |
| `docs/PROMPT_REPLY.md` | `tools/reply_comment.py` | 回一条评论 |
| `docs/EP0_BRIEF.md` | 手工 / ep0 | 第 0 集的旁白稿 |

---

## 二、程序读写、但不发给她的

| 文件 | 谁写 | 谁读 | 说明 |
|---|---|---|---|
| `trade/rules.json` | 人 / `amend.py` | `ledger.py` / `replay.py` | 硬规则（白名单、T+1、佣金、每天 1 元） |
| `trade/account.json` | `ledger.py` | `run_daily` / 策略 / 事实 | 唯一真源：现金、手数、净值 |
| `trade/plans/<date>.json` | `ledger.py lock-plan` | `replay.py` | 每天锁定的计划 |
| `trade/fills.jsonl` / `nav_history.jsonl` | `ledger.py` | `journal.py` / 画曲线 | 成交流水、每日净值 |
| `strategy/current.py` | 她自己（`edit.py`） | `engine.py` → `run_once.py` | **决定挂什么单的就是它** |
| `video/data/facts_<date>.json` | `make_facts.py` | 上面那张表 + `make_script` | 当天事实 |
| `video/data/orders_chart_<date>.json` | `run_daily` | `make_kline_minute` | 她的挂单（画进图里） |
| `video/data/master_fills_<date>.json` | `master_from_ledger.py` | 上图 + `make_facts` | **只有 `bar` 和 `side`** |
| `video/data/kline_coords_<date>.json` | `make_kline_minute --emit-coords` | `make_script` | 价格↔像素，标注不错位的根 |
| `video/assets/prop/*.png` | 画图脚本 | `build_episode` | 图表素材 |
| `video/assets/char/*.png` | `import_char.py` | `build_episode` | 立绘 |
| `video/assets/voice/bNN.mp3` + `.words.json` | `tts.py` | `timing.py` / `build_episode` | 配音与词级时间 |

**程序生成的、不用人碰**：`script.json`、`index.html`、`video/episodes/<date>/` 里的全部东西。

---

## 三、只给人看的（改了不影响片子）

| 文件 | 是什么 |
|---|---|
| `docs/TODO.md` | 待办 + 十条铁律 |
| `docs/PIPELINE.md` | 整条流水线的说明 |
| `docs/INVENTORY.md` | 目录清单（自动生成） |
| `docs/CONTENT_NOTES.md` | 内容取舍的讨论与你的决定 |
| `docs/MASTER_PROJECTION.md` | 主人段的伪装机制（**千万别给她看**） |
| `docs/CHAR_PROMPTS.md` | 立绘生成提示词 |
| `docs/STRATEGY.md` | 策略引擎怎么设计的 |
| `docs/STYLE_BRIEF.md` | 早期风格文档，已过时 |
| `docs/_old/` | 归档的过时文档 |

> 注意：**"只给人看"不等于不重要**。`MASTER_PROJECTION.md` 如果哪天被当成角色层喂进去，整个设定就穿了。

---

## 四、一句话记住

- 想改**她怎么说话** → 改 `PROMPT_SCRIPT.md` 的 `role:begin/end` 之间；
- 想改**她怎么下单** → 让她改 `strategy/current.py`（或你自己改，走 `edit.py --from-file`）；
- 想改**数字口径** → `trade/rules.json`；
- 想改**画面** → `video/tools/*.py`，不是文档。
