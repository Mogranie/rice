"""给鲸鱼娘看的事实：只管今天的盘面，不带账户、不带历史。

为什么拆：账户与历史归 `trade/ledger_view.json`（六张表），
事实只放"今天市场什么样"。两样东西混在一份 JSON 里，她会把账算两遍，
而且 `avg_cost`、`unrealized` 这种派生字段对她毫无意义。

`intraday_freq` 必须留：她手上有 240 根分 K，没有这个字段她不知道那是几分钟一根
（2026-11-06 之前就是丢的，于是"第 26 根"在 1 分钟和 5 分钟里各指一处）。

用法：python video/tools/facts_for_her.py --date 2026-11-05
产出：video/data/facts_her_<date>.json
"""
import argparse
import json
from pathlib import Path

V = Path(__file__).resolve().parents[1]
DATA = V / "data"

KEEP = ("date", "columns", "units_note", "daily", "intraday", "intraday_freq",
        "note", "master")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    a = ap.parse_args()
    src = DATA / f"facts_{a.date}.json"
    facts = json.loads(src.read_text(encoding="utf-8"))

    slim = {k: facts[k] for k in KEEP if k in facts}

    # 订单与成交**不放在这里**：它们在 trade/ledger_view.json 里各有一份，
    # 两边都放就会出现"事实说不动、账里说三张待成交"这种死锁。
    # 事实只管盘面：daily / intraday / note / master。

    dst = DATA / f"facts_her_{a.date}.json"
    # 紧凑写：240 行日 K 用 indent=2 会变成几万行，纯浪费上下文
    dst.write_text(json.dumps(slim, ensure_ascii=False, separators=(",", ":")),
                   encoding="utf-8", newline="\n")
    dropped = sorted(set(facts) - set(slim))
    print(f"[facts_her] {dst.name}｜保留 {list(slim)}｜去掉 {dropped}")


if __name__ == "__main__":
    main()
