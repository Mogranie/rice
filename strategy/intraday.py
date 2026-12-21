"""日内模拟账户：把 `decide(bars, acct)` 放到 **1 分钟 K** 上跑。

## 它到底是什么

不是"另一个策略"，而是**同一套 decide() 的另一个时钟**。程序每推进到一个时钟点，
就把「截至此刻的 1 分钟 K」交给 decide()，问它"你现在想挂什么"：

    A 盘前时钟      D 日 15:00。只拿日 K 的历史（截至 D 的 240 根日 K）→ 决定 D+1 的**底仓**
    B 盘中时钟      D+1 日，从 09:30 开始每 END_MIN 分钟一次。拿当日分钟 K 的累积 → 决定接下来的挂单

## 为什么这样设计（原理，不是口味）

1. **和 `POST-ONLY` 的时间线一致。** 她的日更在收盘后出，她在 D 日收盘"设计" D+1 的单。
   盘前时钟就是这个动作；盘中时钟是她**自己写的程序**在替她连续重算——她自己也说单子不是她定的。
2. **T+1 的形状决定了日内只有「先卖后买」。** 当日买的不能当日卖；能卖的只有昨仓。
   所以 `sellable` 必须从昨仓起算、按当日已卖递减，和 `trade/ledger.check_order` 一字不差。
3. **账本管三件事、策略管别的。** 白名单 / T+1 / 现金 / 整数手是硬规则，在这个模拟账户里同样强制；
   仓位大小、挂几档、挂多远，全归 decide()——那正是要让它自己学的东西。
4. **成交价 = 更优价。** 买 `min(挂价, 本根开盘)`、卖 `max(挂价, 本根开盘)`——
   和 `trade/replay.py` 同一口径，否则回测和实盘对不上账。

## 口径的边界（必须知道，否则数字会被读成承诺）

- **1 分钟数据只有 9 个交易日**（新浪 `stock_zh_a_minute` 单次回溯上限，2026-11-16 实测）。
  9 天算不出统计显著，这里只发方向信号，不发业绩承诺。
- **每根 1 分钟只有 OHLC**，同一根内看不出"先摸高还是先摸低"。所以**同一根里卖单与买单不会同时成交**：
  先处理卖单（先卖后买才是 T+1 允许的形态），这根里就不再接买单。
- 每天 238 根（14:57–14:59 的尾盘集合竞价有时缺根），序号一律用 `dt` 算，不按数组下标。
- 决策是两段式的：盘中时钟决定"接下来的挂单"，而**当日结束时未成交的单作废**，不留到次日——
  真实的日内策略也是收盘撤单。

用法：
    python -m strategy.intraday --date 2026-11-16
    python -c "import sys; sys.path.insert(0,'strategy'); import intraday as I; print(I.fmt(I.run(E.load())))"
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import engine as E  # noqa: E402

RICE = HERE.parent
M1_DIR = RICE / "video" / "data"

# A 股交易时段（分钟序号 1-based，和 video/tools/intraday_grid 的 240 根网格一致）
SESSIONS = (("09:31", "11:30"), ("13:01", "15:00"))
SESSION_LEN = 240

# 盘中时钟间隔：每隔 CLOCK_MIN 分钟问一次 decide()。
#
# **2026-11-16 改成 1 分钟。** 原来是 5 分钟（和成片的 48 根 5 分钟图同网格），
# 但那是**画面**的粒度，不是**数据**的粒度：她手上一直是逐分钟的 K 线。
# 5 分钟叫一次 + 1 分钟数据 = 粒度错配，而且台词里"每五分钟一次"会让人以为
# 策略建立在 5 分钟 K 上。现在时钟和数据对齐：一天被叫 226 次（盘前 1 + 盘中 225）。
#
# 代价：回测时每个交易日 226 次子进程调用，10 天约 3 分钟。
# 生产不受影响（一天只跑 226 次，约 20 秒）。
CLOCK_MIN = 1
END_MIN = 15          # 收盘前多少分钟之内不再新挂（挂了也来不及成交，只会污染成交率）

# **挂单/撤单的最小间隔**（2026-11-17 定）。
#
# 她**看得见每分钟的 K 线**（信息分辨率仍是 1 分钟，时钟也每分钟叫她一次），
# 但**动手续作只能落在 5 分钟整点上**。
#
# 为什么分开：原来"每分钟撤光再重挂"意味着每张开出去的单最多活 1 分钟——
# 那不是"在某个价位等着"，而是"每分钟重报一次价"。挂单这个动作因此几乎没有信息量，
# 而且和画面的 5 分钟/1 分钟网格都对不上（一分钟里两笔动作挤在同一根 K 上）。
# 单独限制动作频率、不降信息频率，她仍然能看见每一分钟的变化，只是不能每分都改主意。
ACTION_MIN = 5

# **首末两根 5 分钟 K 的窗口内不许交易**（2026-11-17 定）。
#
# 开头那 5 分钟：09:30 那笔是集合竞价，1 分钟 OHLC 里分不出竞价价和连续竞价价
# （11-17 那根 L=1.276 是竞价价，连续竞价最低是 1.279）。既然分不清，
# 就干脆不在这个窗口里成交——比编一个"看起来合理"的价诚实。
# 结尾那 5 分钟同理：收盘集合竞价（14:57–15:00）也一样分不清。
TRADE_SKIP = 5


def can_trade(m: int) -> bool:
    """这一分钟允许成交吗？

    **首末各一根 5 分钟 K 的窗口内不成交**（2026-11-17）。
    m=1 那根覆盖 09:30:00–09:31:00，m=240 覆盖 14:59:00–15:00:00。
    所以禁区是 m ∈ [1,5]（09:30–09:35）和 m ∈ [235,240]（14:54–15:00），
    可成交区间是 m ∈ [6,234]。

    上一版写成 `m > 5` 只挡了低端、没把高端对齐，而且 `can_act` 又被它连带挡住，
    第一个能动手的 5 分钟整点是 m=10（09:40）——看着像"前后各十分钟不交易"。
    """
    return TRADE_SKIP < m <= SESSION_LEN - TRADE_SKIP - 1


def can_act(m: int) -> bool:
    """这一分钟允许挂/撤吗？

    **盘前（m=0）也不许。** 2026-11-17 定：交易只发生在 09:35–14:55，
    09:25 那笔"盘前挂单"本来就是模型为了方便凭空加的时点——
    它既不在交易时段里，又正好卡在集合竞价截止处，是 1.276 那种假成交的源头。
    现在第一个能动手的时点是 m=5（09:35），也就是**第一根 5 分钟 K 收完**的那一刻：
    此时第一根 5 分钟 K 的信息她全有，指令从第二根 5 分钟 K 起生效。

    她仍然**可以利用全部信息**（每分钟都被叫、看得见每一分钟）——
    受限制的只是"什么时候可以发指令"。
    """
    if m <= 0:
        return False
    return m % ACTION_MIN == 0 and m <= SESSION_LEN - TRADE_SKIP - 1

# 给她多少天的分钟 K 历史（含当天）。只给当天的话，她算不出任何跨日的日内特征——
# 比如"过去几天日内振幅多大""昨天的日内高低点在哪"，而这些正是判断"今天值不值得做"的依据。
INTRADAY_HISTORY_DAYS = 5

START_CASH = 10_000.0
LOT = 100


# ───────────────────────── 时间网格 ─────────────────────────

def _session_of(hhmm: str) -> int:
    return 0 if hhmm <= "11:30" else 1


def m1_index(dt: str) -> int | None:
    """`2026-11-16 09:31:00` → 1（当日第 1 根 1 分钟）。不在交易时段内返回 None。

    只认 `dt`，不认数组下标：新浪那天常常只给 238 根（尾盘集合竞价缺根），
    按下标当序号会整体错位，`intraday_grid.py` 的教训。
    """
    hhmm = dt[11:16]
    si = _session_of(hhmm)
    a, b = SESSIONS[si]
    if not (a <= hhmm <= b):
        return None
    h, m = int(hhmm[:2]), int(hhmm[3:])
    if si == 0:
        mins = (h - 9) * 60 + m - 31
    else:
        # 下午锚在 13:01（覆盖 13:00–13:01）→ 第 121 根，和早上"09:31 → 第 1 根"
        # 对称。原来写 121，让 13:00 成了第 121 根，整段下午往后错一格，
        # 于是"5 分钟整点"落在 13:19 / 13:34 这种 5n−1 的时刻上（2026-11-17 修）。
        mins = 119 + (h - 13) * 60 + m
    return mins + 1


def minutes_of(hhmm: str) -> int:
    """`HH:MM` → 第几根 1 分钟（1..240）。上午/下午按断崖处理。"""
    return m1_index(f"0000-00-00 {hhmm}:00") or 0


# ───────────────────────── 数据 ─────────────────────────

def load_minute_days() -> list[dict]:
    """本地所有 1 分钟缓存，一天一条：{date, bars:[{dt,m,x,o,h,l,c}], ohlc}"""
    out = []
    for p in sorted(M1_DIR.glob("588000_m1_*.json")):
        date = p.stem.replace("588000_m1_", "")
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        bars = []
        for r in raw:
            m = m1_index(r["dt"])
            if m is None or m < 1 or m > SESSION_LEN:
                continue
            bars.append({"dt": r["dt"], "m": m, "o": float(r["open"]), "h": float(r["high"]),
                         "l": float(r["low"]), "c": float(r["close"]),
                         "v": float(r.get("volume") or 0)})
        if len(bars) < 100:
            continue
        bars.sort(key=lambda b: b["m"])
        out.append({"date": date, "bars": bars,
                    "open": bars[0]["o"], "close": bars[-1]["c"],
                    "high": max(b["h"] for b in bars), "low": min(b["l"] for b in bars)})
    return out


def load_daily() -> list[dict]:
    """日 K：优先用 backtest.load_bars（已修成"覆盖最长那份"）。"""
    import backtest as B
    return B.load_bars()


# ───────────────────────── 撮合 ─────────────────────────

class Book:
    """一个模拟账户。硬规则（T+1/现金/整数手）在这里强制，和账本同一套判据。"""

    def __init__(self, cash=START_CASH, lots=0, avg=0.0):
        self.cash = cash
        self.lots = lots
        self.avg = avg
        self.lots_yesterday = lots      # 本日可卖上限
        self.sold_today = 0
        self.bought_today = 0
        self.sold_amt_today = 0.0       # 今日卖出总金额，用来算加权卖出均价
        self.fee_paid = 0.0

    def newday(self):
        self.lots_yesterday = self.lots
        self.sold_today = 0
        self.bought_today = 0
        self.sold_amt_today = 0.0

    def sold_avg_today(self) -> float:
        """今日卖出加权均价。**日内做 T 唯一的正确参照系**：
        买回价必须低于它，否则那个"T"就是把仓位高价卖掉、再高价买回来的亏本生意。"""
        # **除以股数，不是手数**（2026-11-17 修）。
        # `sold_amt_today` 累加的是**金额**（手数 × 100 × 价），除以手数会得到
        # 一个比真实均价大 100 倍的数（1.291 → 129.1），于是"买回价必须低于卖出均价"
        # 这条永远成立，她永远以现价立刻买回，做 T 的价差纪律形同虚设。
        return (self.sold_amt_today / (self.sold_today * 100.0)) if self.sold_today else 0.0

    def sellable(self) -> int:
        return max(0, min(self.lots, self.lots_yesterday - self.sold_today))

    def nav(self, price: float) -> float:
        return self.cash + self.lots * LOT * price

    def _fee(self, amount: float) -> float:
        return max(amount * 5e-05, 0.1)

    def can(self, side: str, lots: int, price: float) -> str:
        """返回空串 = 可以下单；否则是拒单理由。"""
        if lots <= 0:
            return "手数必须是正整数"
        if side == "sell":
            if lots > self.sellable():
                return f"违反 T+1：今日可卖 {self.sellable()} 手，委托卖 {lots} 手"
            if lots > self.lots:
                return f"持仓不足：{self.lots} 手"
        else:
            amount = lots * LOT * price
            if amount + self._fee(amount) > self.cash + 1e-9:
                return f"现金不足：需 {amount + self._fee(amount):.2f}，有 {self.cash:.2f}"
        return ""

    def fill(self, side: str, lots: int, price: float):
        amount = lots * LOT * price
        fee = self._fee(amount)
        if side == "buy":
            self.avg = (self.avg * self.lots + price * lots) / max(1, self.lots + lots)
            self.cash -= amount + fee
            self.lots += lots
            self.bought_today += lots
        else:
            self.cash += amount - fee
            self.lots -= lots
            self.sold_today += lots
            self.sold_amt_today += amount
            if self.lots == 0:
                self.avg = 0.0
        self.fee_paid += fee
        self.cash = round(self.cash, 2)


def _try_fill(order: dict, bar: dict) -> float | None:
    """一张**限价**单在这一根里能不能成交；能则返回成交价（更优价）。"""
    side, p = order["side"], float(order["price"])
    if side == "buy":
        if bar["l"] > p:
            return None
        return round(min(p, bar["o"]), 4)
    if bar["h"] < p:
        return None
    return round(max(p, bar["o"]), 4)


class OrderBook:
    """工作单簿。

    ## 为什么必须有这一层

    2026-11-16 定下的接口：**她的动作有且只有「挂单」和「撤单」**（市价单只是挂单的一种）。
    这和真实交易一致——策略不直接改账户，它只能往订单簿里放单。

    这个约束不是形式主义，它改变了两件事：

    1. **没提到的单不会自动撤。** 旧版每个时钟点"整队替换"，等于框架每 5 分钟
       替她撤一次单——那不是她的决定。现在想撤必须自己发 `{"cancel": id}`。
    2. **她必须自己处理"挂着没成交"这件事。** 旧版挂了就走，不成交也不管；
       现在那单一直在 `open_orders` 里，她不撤就一直挂着，会持续占用 T+1/现金额度。
    """

    def __init__(self):
        self._o: dict[str, dict] = {}
        self._seq = 0

    def add(self, o: dict, src: str) -> str:
        self._seq += 1
        oid = f"o{self._seq}"
        self._o[oid] = dict(o, id=oid, src=src)
        return oid

    def cancel(self, oid: str) -> bool:
        return self._o.pop(oid, None) is not None

    def clear(self) -> None:
        self._o.clear()

    def live(self) -> list:
        """给策略看的工作单。价格是**挂出去时的价**，不是现价。"""
        out = []
        for oid, o in self._o.items():
            item = {"id": oid, "side": o["side"], "lots": int(o["lots"])}
            if o.get("type") == "market":
                item["type"] = "market"
            else:
                item["price"] = round(float(o["price"]), 4)
            out.append(item)
        return out

    def items(self) -> list:
        return list(self._o.items())


# ───────────────────────── 主循环 ─────────────────────────

def run(src: str, *, days: list[dict] | None = None, daily: list[dict] | None = None,
        start: str = "", verbose: bool = False) -> dict:
    days = days if days is not None else load_minute_days()
    daily = daily if daily is not None else load_daily()
    if not days:
        return {"error": "没有 1 分钟缓存（video/data/588000_m1_*.json）"}

    book = Book()
    trades, day_rows = [], []
    # 订单层面的汇总：挂了多少、自己撤了多少、成交的单活了多久。
    # 这三个数回答的是「挂单这个动作到底在起什么作用」——
    # 如果每张单只活一分钟，那它不是"在某个价位等着"，而是"每分钟重报一次价"。
    agg = {"placed": 0, "cancelled": 0, "lifetimes": [], "expired": 0, "gated": 0}
    for di, d in enumerate(days):
        if start and d["date"] < start:
            continue
        book.newday()
        hist = [b for b in daily if b["date"] <= d["date"]]
        if len(hist) < 20:
            day_rows.append({"date": d["date"], "skip": "日 K 不足 20 根，不建仓"})
            continue

        bars = d["bars"]
        last_price = d["open"]
        ob = OrderBook()
        day_trades = []
        ostat = {"placed": 0, "cancelled": 0, "lifetimes": []}
        _birth: dict[str, int] = {}

        # 过去几天的分钟 K：**只算一次**，每个时钟点拼上"今天到此为止"那一段。
        # 不预拼的话，每个时钟点都要重建 1200 个 dict，226 次/天 × 10 天 = 270 万次，
        # 回测会慢到没法用。
        _prev_days = days[max(0, di - (INTRADAY_HISTORY_DAYS - 1)):di]
        hist5_flat: list[dict] = []
        for _pd in _prev_days:
            for _b in _pd["bars"]:
                hist5_flat.append({"d": _pd["date"], "m": _b["m"], "o": _b["o"],
                                   "h": _b["h"], "l": _b["l"], "c": _b["c"], "v": _b["v"]})

        def clock(now_m: int):
            """问一次 decide()，返回它这一轮的动作（挂单 / 撤单）。

            `now_m = 0` 是**盘前**：今天还没开盘，她手上只有到昨天收盘为止的日 K。
            **盘前绝不能看到今天那根日 K**（2026-11-16 修前瞻偏差）：那时候
            今天还没开，把今天的开高低收交给她等于让她未卜先知。
            """
            if now_m <= 0:
                sub_bars = hist[:-1] if (hist and hist[-1]["date"] == d["date"]) else hist
                intraday = []
                acct_close = sub_bars[-1]["close"] if sub_bars else hist[-1]["close"]
            else:
                intraday = [b for b in bars if b["m"] <= now_m]
                sub_bars = hist[:-1] + [{
                    "date": d["date"],
                    "open": d["open"], "high": max(b["h"] for b in intraday),
                    "low": min(b["l"] for b in intraday), "close": intraday[-1]["c"],
                    "vol": sum(b["v"] for b in intraday)}]
                acct_close = intraday[-1]["c"]
            acct = {"cash": round(book.cash, 2), "lots": book.lots,
                    "sellable": book.sellable(), "avg_cost": book.avg or None,
                    "nav": round(book.nav(acct_close), 2), "close": acct_close,
                    # 今天已经做过什么：没有这几个数，decide() 就不知道自己上午卖过没有，
                    # 也就写不出「卖掉的那部分在低点接回来」——只能不停往外减。
                    "lots_yesterday": book.lots_yesterday,
                    "sold_today": book.sold_today,
                    "bought_today": book.bought_today,
                    "sold_avg_today": round(book.sold_avg_today(), 4),
                    "open_orders": ob.live(),
                    "intraday": [{"m": b["m"], "o": b["o"], "h": b["h"],
                                  "l": b["l"], "c": b["c"], "v": b["v"]} for b in intraday],
                    # **过去几天的分钟 K + 今天到现在为止**，都是 1 分钟粒度。
                    # 只给当天的话她算不出任何跨日的日内特征（过去几天日内振幅多大、
                    # 昨天高低点在哪），而这些正是"今天值不值得动手"的依据。
                    # 盘前=只有历史几天；盘中=历史几天 + 今天累计。
                    "intraday_5d": hist5_flat + [
                        {"d": d["date"], "m": b["m"], "o": b["o"], "h": b["h"],
                         "l": b["l"], "c": b["c"], "v": b["v"]} for b in intraday],
                    "intraday_days": [x["date"] for x in _prev_days] + [d["date"]],
                    "clock": {"session": now_m,
                              "minutes_left": SESSION_LEN - now_m if now_m else SESSION_LEN}}
            try:
                return E.decide(src, sub_bars, acct)
            except E.StrategyError as e:
                raise SystemExit(f"[intraday] {d['date']} 第 {now_m} 根 decide() 失败：{e}")

        def _sig(o) -> tuple:
            return (o.get("side"), int(o.get("lots") or 0),
                    "market" if o.get("type") == "market" else "limit",
                    None if o.get("type") == "market" else round(float(o.get("price") or 0), 3))

        def apply(actions: list, tag: str, m: int):
            """把她的动作落进订单簿：先撤单（释放额度），再挂新单。

            **等价动作忽略**：撤了再挂一张一模一样的单，订单簿没变——就当没发生，
            原单继续活着。否则一天会攒出十几条无意义的"挂单→撤单"
            （台词逐条念必然超长，图上也是一排同样的虚线）。
            """
            _pre = sorted(_sig(o) for _, o in ob.items())
            _post = {k: dict(v) for k, v in ob.items()}
            for _a in actions:
                if "cancel" in _a:
                    _post.pop(str(_a["cancel"]), None)
            _k = 0
            for _a in actions:
                if "cancel" not in _a:
                    _post[f"_n{_k}"] = dict(_a)
                    _k += 1
            if _pre and sorted(_sig(o) for o in _post.values()) == _pre:
                return
            for a in actions:
                if "cancel" in a:
                    if not ob.cancel(str(a["cancel"])):
                        trades.append({"date": d["date"], "m": m, "status": "cancel-miss",
                                       "oid": str(a["cancel"]), "src": tag})
                    else:
                        ostat["cancelled"] += 1
                    continue
            for a in actions:
                if "cancel" in a:
                    continue
                oid = ob.add(a, tag)
                # 记下出生时刻，用来算「一张单挂了多久」——这是判断"挂单"到底在起什么作用的关键
                _birth[oid] = m
                ostat["placed"] += 1

        # ── 盘前：第一轮决定（就是"第一个 tick"，不是特殊模式）──
        if can_act(0):
            apply(clock(0), "pre", 0)

        # ── 盘中 ──
        for b in bars:
            m = b["m"]

            # ① **先撮合本根**：用的是之前时钟点挂出去的单
            # ② **再叫策略**：本根已经走完，她看到的是完整的一分钟
            #
            # 顺序不能反。2026-11-16 修：原来是"先决策后撮合"，而 `clock(m)` 拿到的
            # `intraday` 已经包含第 m 根的收盘——等于让她**用第 m 根的收盘价知识，
            # 在第 m 根的开盘价成交**。她说"每走完一分钟叫一次"，那她的单就该从下一根起。
            # 这和盘前那个前瞻偏差是同一类错，只是藏在循环顺序里，更难看出来。

            # 撮合：**市价单先成**（按本根开盘），再按离开盘远近成限价单。
            # 先卖后买（T+1 只允许这个方向），同一根里卖过就不再接买单。
            sold_here = False
            for oid, o in sorted(ob.items(),
                                 key=lambda kv: (kv[1].get("type") != "market",
                                                 abs(float(kv[1].get("price", b["o"])) - b["o"]))):
                # **盘前挂的单不参与开盘集合竞价**（2026-11-17 定）。
                # 09:30 那笔是竞价成交价（11-17 是 1.276），而她盘前决策在 09:25——
                # 竞价已经结束，单子递不进去。所以她那批单从第 2 根（09:32）才开始生效，
                # 拿到的是连续竞价的价，不是竞价价。
                # 否则会出现"1.276 成交"这种**要求单子在 09:25 前以 ≤1.276 挂出**才可能的价格。
                if not can_trade(m):
                    continue          # 首/末 5 分钟窗口内不成交（见 TRADE_SKIP）
                if o["side"] != "sell":
                    continue
                f = round(b["o"], 4) if o.get("type") == "market" else _try_fill(o, b)
                if f is None:
                    continue
                why = book.can("sell", int(o["lots"]), f)
                if why:
                    ob.cancel(oid)
                    trades.append({"date": d["date"], "m": m, "status": "rejected",
                                   "side": "sell", "lots": int(o["lots"]), "price": f,
                                   "reason": why, "src": o.get("src", "")})
                    continue
                book.fill("sell", int(o["lots"]), f)
                ob.cancel(oid)
                ostat["lifetimes"].append(m - _birth.get(oid, m))
                sold_here = True
                rec = {"date": d["date"], "m": m, "time": f"{b['dt'][11:16]}", "side": "sell",
                       "lots": int(o["lots"]), "price": f, "src": o.get("src", ""),
                       "note": o.get("note", ""),
                       # 挂价与成交价分开记：**两者之差就是这个撮合模型的乐观量**
                       # （挂在 1.322、成交 1.321 = 模型送了她一个 tick）。
                       "limit": (None if o.get("type") == "market"
                                 else round(float(o["price"]), 4))}
                trades.append(rec)
                day_trades.append(rec)
            if not sold_here:
                for oid, o in sorted(ob.items(),
                                     key=lambda kv: (kv[1].get("type") != "market",
                                                     abs(float(kv[1].get("price", b["o"])) - b["o"]))):
                    if not can_trade(m):
                        continue          # 首/末 5 分钟窗口内不成交（同上面卖单那段）
                    if o["side"] != "buy":
                        continue
                    f = round(b["o"], 4) if o.get("type") == "market" else _try_fill(o, b)
                    if f is None:
                        continue
                    why = book.can("buy", int(o["lots"]), f)
                    if why:
                        ob.cancel(oid)
                        trades.append({"date": d["date"], "m": m, "status": "rejected",
                                       "side": "buy", "lots": int(o["lots"]), "price": f,
                                       "reason": why, "src": o.get("src", "")})
                        continue
                    book.fill("buy", int(o["lots"]), f)
                    ob.cancel(oid)
                    ostat["lifetimes"].append(m - _birth.get(oid, m))
                    rec = {"date": d["date"], "m": m, "time": f"{b['dt'][11:16]}", "side": "buy",
                           "lots": int(o["lots"]), "price": f, "src": o.get("src", ""),
                           "note": o.get("note", ""),
                           "limit": (None if o.get("type") == "market"
                                     else round(float(o["price"]), 4))}
                    trades.append(rec)
                    day_trades.append(rec)
            last_price = b["c"]

            if m % CLOCK_MIN == 0 and m <= SESSION_LEN - END_MIN:
                # 每分钟都叫她（信息不变），但**只有 5 分钟整点才能动手**。
                # 不是整点时，她的动作一律不执行——她看到的仍是这一分钟的完整 K 线，
                # 只是改不了主意。
                if can_act(m):
                    apply(clock(m), f"m{m}", m)
                else:
                    agg["gated"] += 1

        unfilled = ob.live()
        ob.clear()          # 当日单日终作废
        agg["placed"] += ostat["placed"]
        agg["cancelled"] += ostat["cancelled"]
        agg["lifetimes"] += ostat["lifetimes"]
        agg["expired"] += len(unfilled)

        # lots_start 是**当天开盘时的持仓**（newday 刚把 lots 抄进 lots_yesterday）。
        # 没有它就只能拿"昨天收盘 vs 今天收盘"比，那是跨日持仓变化，不是"今天卖飞没卖飞"。
        day_rows.append({
            "date": d["date"], "trades": len(day_trades),
            "lots": sum(t["lots"] for t in day_trades),
            "nav": round(book.nav(last_price), 2),
            "lots_start": book.lots_yesterday,
            "lots_end": book.lots, "avg": round(book.avg, 4) if book.avg else None,
            "sellable_end": book.sellable(),
            "sell_lots": sum(t["lots"] for t in day_trades if t["side"] == "sell"),
            "buy_lots": sum(t["lots"] for t in day_trades if t["side"] == "buy"),
            "unfilled": len(unfilled),
        })
        if verbose:
            print(f"  {d['date']}  成交 {len(day_trades)} 笔  收 {last_price:.3f}  "
                  f"净值 {day_rows[-1]['nav']:,.2f}  持仓 {book.lots} 手"
                  f"  日终未撤 {len(unfilled)} 张")

    done = [r for r in day_rows if "nav" in r]
    navs = [r["nav"] for r in done]
    peak, mdd = START_CASH, 0.0
    for v in navs:
        peak = max(peak, v)
        mdd = max(mdd, 1 - v / peak)
    n = len(done)
    return {
        "days": n,
        "span": f"{done[0]['date']}~{done[-1]['date']}" if done else "无",
        "final_nav": navs[-1] if navs else START_CASH,
        "return_pct": round((navs[-1] / START_CASH - 1) * 100, 2) if navs else 0.0,
        "max_drawdown_pct": round(mdd * 100, 2),
        "trades": trades,
        "events": len(trades),
        "events_per_day": round(len(trades) / n, 2) if n else 0.0,
        "trades_per_day": round(sum(t["lots"] for t in trades) / n, 2) if n else 0.0,
        "buys": sum(1 for t in trades if t["side"] == "buy"),
        "sells": sum(1 for t in trades if t["side"] == "sell"),
        "days_with_trade": len({t["date"] for t in trades}),
        # 卖飞日：当天卖出过、收盘持仓却比开盘少（没能买回来）。
        # 「卖了没接回」在这个角色身上是最贵的一种错——她的底仓是命，不是筹码。
        "fly_days": sum(1 for r in done if r["sell_lots"] > 0 and r["lots_end"] < r["lots_start"]),
        "roundtrip_days": sum(1 for r in done if r["sell_lots"] > 0 and r["buy_lots"] > 0),
        # 全程拿到过的最大手数。**这是活跃度的物理天花板**：
        # 一天最多做一次完整 T（卖出 + 买回），所以手/日 的上限是 2×max_lots。
        # 15% 仓位在 1.3 元只够 11 手 → 天花板 22 手/日，怎么努力都到不了 26。
        # 没有这个数，她只会一遍遍改触发条件，永远改不到点子上。
        "max_lots": max((r["lots_start"] for r in done), default=0),
        # 订单层面：挂了多少、自己撤了多少、成交的单活了多久。
        # 用来判断「挂单」到底是不是"在某个价位等着"——如果存活中位数≈1 分钟，
        # 那它其实是"每分钟重报一次价"，排队深度这个变量几乎不起作用。
        "order_stats": {
            "placed": agg["placed"],
            "cancelled": agg["cancelled"],
            "expired": agg["expired"],
            "lifetime_median": (sorted(agg["lifetimes"])[len(agg["lifetimes"]) // 2]
                                if agg["lifetimes"] else None),
            "lifetime_max": max(agg["lifetimes"]) if agg["lifetimes"] else None,
        },
        "day_rows": day_rows,
    }


def fmt(res: dict) -> str:
    if res.get("error"):
        return f"日内模拟跑挂了：{res['error']}"
    return (f"{res['days']} 个交易日（{res['span']}）｜期末 {res['final_nav']:,.2f} 元"
            f"（{res['return_pct']:+.2f}%）｜最大回撤 {res['max_drawdown_pct']:.2f}%"
            f"｜成交 {res['events']} 笔（买 {res['buys']} / 卖 {res['sells']}，"
            f"{res['days_with_trade']} 天）｜事件/日 {res['events_per_day']}｜手/日 {res['trades_per_day']}")


if __name__ == "__main__":
    import argparse
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="把策略放到 1 分钟 K 上跑（日内模拟）")
    ap.add_argument("--start", default="")
    ap.add_argument("--file", default="", help="策略文件，默认 current.py")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    _src = Path(a.file).read_text(encoding="utf-8") if a.file else E.load()
    r = run(_src, start=a.start, verbose=a.verbose)
    print(fmt(r))
    for t in r.get("trades", []):
        print(f"  {t['date']} {t['time']}  {t['side']:<4} {t['lots']:>2} 手 @ {t['price']:.3f}"
              f"  ← {t['src']}")
