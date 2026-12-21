"""策略引擎：单子由程序定，程序由她改。

    策略 = strategy/current.py（一段 Python，接口 decide(bars, acct) -> [order]）
    四道闸：AST 白名单 → 子进程超时 → 输出校验 → 回测
    不过闸就不采用，老版本继续跑；改的程序由 edit.py 收，带 diff 留档

为什么拆成这样：模型写单子不可复现、说不清依据、也没法回测；
写成程序就都能。所以她只改规则，不改今天的单。

策略引擎：把"决定挂什么单"这件事从模型手里拿回来。

- 策略是一段 Python（`strategy/current.py`），接口固定：`decide(bars, acct) -> [order]`
- 引擎先做 AST 白名单校验（不许 import / open / exec / 双下划线属性），
  再在**子进程**里带超时跑一遍，最后校验输出（条数、价格、手数、现金、可卖）。
- 任何一步不过 → 直接用兜底策略（不下单），绝不让坏掉的代码碰到账本。

为什么不用 exec 直接跑：策略是模型改的，模型会出错；出错要挡住，而不是让账本去背。
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RICE = HERE.parent

# 只留硬规则：价格离谱、卖超过可卖、买超过现金。
# 单子条数 / 手数 / 单笔金额都不在这里卡——那是她策略里的事，账本另有 15% 单日净变动兜底。
# 价格护栏。**它只是防手滑打错数量级，不是风控**——
# 限价单挂得再远也不会吃亏：成交价永远取更优一侧（买 min(挂价,开盘)、卖 max(挂价,开盘)），
# 挂远的结果只能是"不成交"。所以这里给得很宽。
# 2026-11-16 从 0.20 放宽到 0.50：当天她把止盈挂在 +20.2%，正好被 20% 的边界卡掉，
# 那是一条完全合法的单。真正需要防的是 1.28 打成 12.8 这种数量级错误。
PRICE_BAND = 0.50
BANNED_CALLS = {"open", "exec", "eval", "compile", "__import__", "input",
                "globals", "locals", "vars", "breakpoint", "dir", "help",
                # 反射走私：getattr(obj, "__class__") 的字符串参数 AST 看不见，
                # 这类调用必须整条禁掉，否则白名单形同虚设。
                "getattr", "setattr", "delattr", "type", "object", "super",
                "memoryview", "classmethod", "staticmethod", "property"}
BANNED_NODES = (ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal)


class StrategyError(RuntimeError):
    pass


def check_source(src: str) -> None:
    """AST 白名单。改策略的人（模型）可能写出任何东西，这里只放行纯计算。"""
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        raise StrategyError(f"语法错：{e.msg}（第 {e.lineno} 行）") from None

    if "def decide" not in src:
        raise StrategyError("缺少 decide(bars, acct) 函数")

    for node in ast.walk(tree):
        if isinstance(node, BANNED_NODES):
            raise StrategyError(f"不许 import / global / nonlocal（第 {node.lineno} 行）")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in BANNED_CALLS:
                raise StrategyError(f"不许调用 {node.func.id}()（第 {node.lineno} 行）")
        if isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            raise StrategyError(f"不许碰双下划线属性 {node.attr}（第 {node.lineno} 行）")
        if isinstance(node, ast.Name) and node.id in ("__builtins__", "__import__"):
            raise StrategyError("不许碰 __builtins__")


_RUNNER = r"""
import json, sys, math
payload = json.load(sys.stdin)
src = payload["src"]
# __builtins__ 必须显式置空：不写的话 CPython 会自动注入完整 builtins。
# 但白名单给得太窄也是错——2026-11-16 她写 to-the-letter 的正常代码用了
# `isinstance(...)`，直接 NameError 挂了，白报一次「策略出错」。
# 下面这批都是**纯函数**：不碰文件、不碰进程、不做反射，放进来不削弱隔离。
ns = {"__name__": "strategy", "__builtins__": {}, "math": math,
      "len": len, "min": min, "max": max, "abs": abs, "round": round, "sum": sum,
      "range": range, "enumerate": enumerate, "sorted": sorted, "float": float,
      "int": int, "str": str, "zip": zip, "list": list, "dict": dict, "set": set,
      "any": any, "all": all, "reversed": reversed,
      "isinstance": isinstance, "bool": bool, "tuple": tuple, "frozenset": frozenset,
      "divmod": divmod, "pow": pow, "map": map, "filter": filter,
      "chr": chr, "ord": ord, "format": format}
exec(compile(src, "current.py", "exec"), ns)
out = ns["decide"](payload["bars"], payload["acct"])
sys.stdout.write(json.dumps(out, ensure_ascii=False))
"""


def run(src: str, bars: list, acct: dict, timeout: float = 6.0) -> list:
    check_source(src)
    payload = json.dumps({"src": src, "bars": bars, "acct": acct}, ensure_ascii=False)
    # **子进程的 stdin 必须也是 utf-8**。父进程这边用 utf-8 写，子进程默认拿 cp936 读
    # （计划任务、干净终端都没有 PYTHONIOENCODING），中文注释会被解成 lone surrogate，
    # `compile()` 一碰就抛 UnicodeEncodeError —— 而且只在没有该环境变量的机器上才炸。
    # 2026-11-09 计划任务是这么失败的：程序定单挂了，全天不出单。
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    try:
        r = subprocess.run([sys.executable, "-c", _RUNNER], input=payload,
                           capture_output=True, text=True, encoding="utf-8",
                           env=env, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise StrategyError(f"跑超时（>{timeout:g} 秒）——大概是死循环") from None
    if r.returncode != 0:
        tail = (r.stderr or "").strip().splitlines()[-3:]
        raise StrategyError("运行出错：" + " | ".join(tail))
    try:
        return json.loads(r.stdout)
    except json.JSONDecodeError:
        raise StrategyError("decide() 没返回合法的 JSON") from None


def validate(orders, acct: dict) -> list:
    """输出校验。不合格就整份丢，不"修一修凑合用"——凑合出来的单子没人能解释。

    ## 协议（2026-11-16 统一）

    她的动作**有且只有两种：挂单、撤单**。市价单只是挂单的一种（不带价格）。

        挂限价单  {"side": "buy"|"sell", "lots": 3, "price": 1.234}
        挂市价单  {"side": "buy"|"sell", "lots": 3, "type": "market"}
        撤单      {"cancel": "o7"}

    **没提到的工作单不会自动撤。** 这就是真实订单簿的行为：单子挂出去就在那儿，
    要它走就得自己撤。日终统一作废（都是当日单）。
    这条约束的意义：策略不能直接改账户，它只能往订单簿里放单——和真实交易一样。
    """
    if not isinstance(orders, list):
        raise StrategyError("decide() 必须返回 list")

    close = float(acct.get("close") or 0)
    cash = float(acct.get("cash") or 0)
    sellable = int(acct.get("sellable") or 0)
    live = {str(o.get("id")): o for o in (acct.get("open_orders") or [])}
    # 撤单/挂卖单会占用同一批量，按先后顺序算：先撤（释放额度），再挂。
    out = []
    cancels = []

    for i, o in enumerate(orders):
        if not isinstance(o, dict):
            raise StrategyError(f"第 {i+1} 条不是对象")

        # ── 撤单 ──
        if "cancel" in o:
            oid = str(o.get("cancel") or "")
            if oid not in live:
                raise StrategyError(f"第 {i+1} 条撤单 {oid!r} 不在工作单里（现有：{sorted(live)}）")
            cancels.append(oid)
            live.pop(oid, None)
            out.append({"cancel": oid})
            continue

        # ── 挂单 ──
        side = str(o.get("side") or "")
        if side not in ("buy", "sell"):
            raise StrategyError(f"第 {i+1} 条 side 只能是 buy/sell")
        is_mkt = str(o.get("type") or "limit") == "market"
        try:
            lots = int(o.get("lots"))
        except (TypeError, ValueError):
            raise StrategyError(f"第 {i+1} 条 lots 不是整数") from None
        if lots < 1:
            raise StrategyError(f"第 {i+1} 条手数必须是正整数")

        if is_mkt:
            # 市价单没有价格：用现价估算资金占用，实际成交价由撮合定
            price = close
            ref = close
        else:
            try:
                price = float(o.get("price"))
            except (TypeError, ValueError):
                raise StrategyError(f"第 {i+1} 条 price 不是数字") from None
            # ±PRICE_BAND 的容差：跌停价正好是 -20%，浮点算出来是 -20.000000000000004%，
            # 不给 1e-9 的余量，一条合法的跌停卖单会被判成"离现价太远"。
            if close and abs(price / close - 1) > PRICE_BAND + 1e-9:
                raise StrategyError(f"第 {i+1} 条价格 {price} 离现价 {close} 太远")
            ref = price

        amount = ref * lots * 100
        if side == "sell" and lots > sellable:
            raise StrategyError(f"第 {i+1} 条要卖 {lots} 手，但只有 {sellable} 手能卖（T+1）")
        if side == "buy":
            if amount > cash:
                raise StrategyError(f"第 {i+1} 条买 {amount:.0f} 元，现金只有 {cash:.0f}")
            cash -= amount
        item = {"side": side, "lots": lots, "note": str(o.get("note") or "")[:60]}
        if is_mkt:
            item["type"] = "market"
        else:
            item["price"] = round(price, 4)
        out.append(item)

    return out


def decide(src: str, bars: list, acct: dict) -> list:
    return validate(run(src, bars, acct), acct)


def load(path: Path | None = None) -> str:
    """读她当前那份策略。**没有就是没有**——绝不拿别人写的一份顶上。"""
    p = path or (HERE / "current.py")
    return p.read_text(encoding="utf-8") if p.exists() else ""


def bars_from_cache(limit: int = 120) -> list:
    """从日 K 缓存里取最近 limit 根（升序）。

    **必须和 `backtest.load_bars` 同一个来源。** 2026-11-17 修：
    这里原来按**文件名**排序取最后一个，拿到 `..._20260701_20261104.json`（84 根，只到 11-03），
    而 `backtest.load_bars` 早就改成"按覆盖最长那份取"（269 根，到 11-16）。
    于是同一个问题两个答案：`run_once` 拿两周前的日 K 算趋势，判成向下；
    日内回测用正确的日 K，判成向上。她在片子里说的和账里记的对不上。

    延迟导入是为了避开循环：`backtest` 顶层 `import engine`，这里模块级导入会套娃。
    """
    from backtest import load_bars          # noqa: PLC0415  延迟导入，避免循环
    rows = load_bars()
    if not rows:
        raise StrategyError("找不到日 K 缓存")
    return rows[-limit:]
    return [{"date": r["date"], "open": float(r["open"]), "high": float(r["high"]),
             "low": float(r["low"]), "close": float(r["close"]),
             "vol": float(r.get("volume") or r.get("vol") or 0)} for r in rows]


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="跑一遍当前策略，打印它今天会挂什么单")
    ap.add_argument("--date", default="")
    a = ap.parse_args()
    acc = json.loads((RICE / "trade" / "account.json").read_text(encoding="utf-8"))
    bars = bars_from_cache()
    if a.date:
        bars = [b for b in bars if b["date"] <= a.date]
    acct = {
        "cash": float(acc["cash"]),
        "lots": int(acc["lots"]),
        "sellable": int(acc.get("lots_yesterday") or acc["lots"]),
        "avg_cost": acc.get("avg_cost"),
        "nav": float(acc["nav"]),
        "close": float(bars[-1]["close"]),
    }
    print(json.dumps(acct, ensure_ascii=False))
    for o in decide(load(), bars, acct):
        print(o)
