# 清单

> 自动生成（`python video/tools/gen_inventory.py`）。**别手改，会过期。**

## 根目录

  - `run_daily.py` — 日更全链：一条命令从取数跑到成片。
  - `run_task.py` — 定时任务入口：跑当天日更，日志按日期落到 logs/。
  - `smoke.py` — 全链路冒烟：不调用模型、不渲染，把能自证的环节都跑一遍。
  - `use_episode.py` — 切换到某一期的产物，并把整条视频链重跑一遍。
  - `whale.py` — 把她从 agent 降级为一次纯 LLM 调用。

## docs · 文档

  - `CHAR_PROMPTS.md` — 科技战士鲸鱼娘 · 立绘生成手册
  - `EMOTIONS.md` — 我能做的表情
  - `INVENTORY.md` — 清单
  - `PIPELINE.md` — 流水线（一页纸）
  - `PROMPT_REPLY.md` — 有人在你的片子底下留言
  - `PROMPT_REVIEW.md` — 你在干什么
  - `PROMPT_SCRIPT.md` — 提示词 v5
  - `PROMPT_STRATEGY.md` — 你在改什么
  - `TODO.md` — 白饭计划 · TODO

## trade · 账本与撮合

  - `journal.py` — 生成她的记忆文件 trade/journal.md。
  - `ledger.py` — 白饭计划 · 账户账本（只做硬规则）
  - `ledger_view.py` — 把账本导出成一张**结构化的表**给她看（`trade/ledger_view.json`）。
  - `matching.py` — 把成交一一配到挂单上。
  - `replay.py` — 按当日分钟 K 回放挂单：影线触及即成交。

## strategy · 她的交易程序

  - `backtest.py` — 策略回测：按"收盘定单、次日成交"的口径，把一套策略在过去 N 天里跑一遍。
  - `current.py`
  - `edit.py` — 她改自己的策略程序。
  - `engine.py` — 策略引擎：单子由程序定，程序由她改。
  - `run_once.py`
  - `selftest.py` — 沙箱冒烟测试：故意提交几段恶意代码，必须全部被拒。

## video/tools · 出片工具

  - `add_bgm.py` — 给成片铺一层背景音乐。
  - `build_episode.py` — 把 script.json 编译成 HyperFrames 的 index.html。
  - `check_episode.py` — 日更片自动质检：字幕一致性 + 槽位完整性 + 时间轴对齐
  - `cleanup.py` — RICE 去繁从简：删临时垃圾、归档过时文档、把不被引用的工具收进 _unused。
  - `ensure_daily.py` — 保证日K缓存里有指定交易日：缺了就用手上的 1 分钟数据合成。
  - `facts_for_her.py` — 给鲸鱼娘看的事实：只管今天的盘面，不带账户、不带历史。
  - `fetch_news.py` — 取财经快讯（新浪财经 7×24），窗口默认 24 小时。
  - `filter_news.py` — 新闻准入：机械召回（只认实体，不判相关性）→ LLM 精筛（判相关性、写关系）。
  - `finalize.py` — 把一期的成品收进 `video/episodes/<date>/` —— 一个目录就是全部交付。
  - `gen_inventory.py` — 自动生成 docs/INVENTORY.md：把目录里的东西和每个脚本的一句话说明扫出来。
  - `import_char.py`
  - `intraday_grid.py` — 1 分钟 / 5 分钟两套网格的唯一换算处。
  - `make_cover.py`
  - `make_daily_chart.py`
  - `make_facts.py` — 组装某一期的 facts.json —— 她会读到的"今天的事实"。
  - `make_kline_minute.py` — 真实分钟 K 线 → 片子素材
  - `make_nav_chart.py` — 画「累计盈亏」折线：从接手的一万块算起，到今天。
  - `make_script.py` — 把她的决定（orders + lines）装配成 script.json。
  - `master_from_ledger.py` — 把她的真实交易记录"投影"成一段猜测（操作层机制，别给她看）。
  - `news_card.py` — 给每条入选新闻写「一句话标题」和「关键数据」。
  - `prep_review.py`
  - `prune_props.py` — 清 props：只留"还被引用的"和"以后还会用到的"，其余删（图都能重新生成）。
  - `redress.py` — 重做某一期的画面与台本（不碰账本）。
  - `regress_script.py` — 回归测试：同一份事实连跑 N 次，看她的输出稳不稳。
  - `reply_comment.py`
  - `retime.py` — 把 index.html 里所有与时间相关的数字按 script.json 重写一遍。
  - `timing.py` — 给 script.json 补齐音频路径、时间轴，以及**按句切换的字幕**。
  - `tts.py` — 把 script.json 里的台词批量合成配音（纯 Python，不依赖 DSH 工具）。
  - `verify_decisions.py` — 她的交稿先过这里：能机械判的，就别指望她自己数。
  - `wrap_cover.py` — 把封面当成片头一帧，拼到成片最前面。

## 数据与产物

- `video\data` — 每天的事实、成交、K 线坐标（可重生成）（60 项）
- `video\assets\char` — 立绘（12 项）
- `video\assets\prop` — 图表素材（27 项）
- `video\assets\voice` — 配音与词级时间（20 项）
- `video\renders` — 渲染器临时输出（成片会被搬进 episodes/）（1 项）
- `video\episodes` — 每期归档（成片 / 封面 / 台本 / 页面 / 决定 / 事实）（5 项）
- `trade\plans` — 每天锁定的计划（3 项）
- `art` — 原始立绘（未抠图）（13 项）
- `logs` — 自动跑的日志（1 项）
