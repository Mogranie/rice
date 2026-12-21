"""1 分钟 / 5 分钟两套网格的唯一换算处。

**为什么单拎出来**：这两套网格原本在四个地方各写了一遍（取序号、算标签、画图、
判"躲对了/卖飞了"），于是同一个"第 26 根"在 1 分钟数据里指向 09:56、在 5 分钟图上
指向 13:10。2026-11-05 那期她自己推成了"13:06 那根"（那组的起点）。

现在只有这一份定义：

    1 分钟  09:31 = 1 … 11:30 = 120，13:01 = 121 … 15:00 = 240
    5 分钟  第 N 根 = 第 N 组的**最后一根** 1 分钟 K，即 ceil(m1 / 5)
            （09:31–09:35 = 第 1 根，标签 09:35；15:00 那根 = 48）

`time_of(m1)` 就是那根 K 的右端点，也是图上时间轴的标签。
"""

M1_PER_DAY = 240
M5_PER_DAY = 48
_OPEN = 9 * 60 + 30          # 09:30


def minutes_of(ts: str) -> int | None:
    """'YYYY-MM-DD HH:MM[:SS]' → 开盘后第几分钟（09:30 = 0）。认不出返回 None。"""
    try:
        hh, mm = int(ts[11:13]), int(ts[14:16])
    except Exception:
        return None
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        return None
    return (hh * 60 + mm) - _OPEN


def grid(ts: str) -> tuple[int, int] | None:
    """时刻 → (1 分钟序号, 5 分钟序号)，都从 1 起，都钳在当日范围内。"""
    mn = minutes_of(ts)
    if mn is None:
        return None
    if mn <= 0:                       # 09:30 及集合竞价：算第一根
        m1 = 1
    elif mn <= 120:                   # 上午 09:31–11:30
        m1 = mn
    elif mn <= 210:                   # 午休（11:31–13:00）：归到上午最后一根
        m1 = 120
    else:                             # 下午 13:01–15:00
        m1 = 120 + (mn - 210)
    m1 = max(1, min(M1_PER_DAY, m1))
    return m1, m5_of_m1(m1)


def m5_of_m1(m1: int) -> int:
    """第 1 分钟序号属于第几根 5 分钟 K（ceil(m1/5)，第 N 组的最后一根是 5N）。"""
    m1 = max(1, min(M1_PER_DAY, int(m1)))
    return (m1 + 4) // 5


def m1_of_m5(m5: int) -> int:
    """第 N 根 5 分钟 K 的右端点，是 1 分钟的第几根（= 5N）。"""
    m5 = max(1, min(M5_PER_DAY, int(m5)))
    return m5 * 5


def time_of(m1: int) -> str:
    """1 分钟序号 → 该根的右端点时钟（'09:31' … '15:00'）。"""
    m1 = max(1, min(M1_PER_DAY, int(m1)))
    base = (_OPEN + m1) if m1 <= 120 else (13 * 60 + (m1 - 120))
    hh, mm = divmod(base, 60)
    return f"{hh:02d}:{mm:02d}"
