"""重做某一期的画面与台本（不碰账本）。

用法：python tools/redress.py --date 2026-11-04 --label "Day 1"
只做：重画 K 线图 → 重装台本 → 重录配音 → 时间轴 → 编译 → 质检。
不重新撮合、不重记账，所以可以安全地对历史某一期重做。
"""

# 用途：只重画图 + 重装台本 + 重录 + 重编译，**不碰账本**。
# 与 run_daily 的分工：run_daily 会 mark 账本、重锁计划；这里只碰产物。
import argparse
import json
import subprocess
import sys
from pathlib import Path

RICE = Path(__file__).resolve().parents[2]
V = RICE / "video"
T = V / "tools"
TRADE = RICE / "trade"


def run(step, cmd, cwd=None):
    print(f"\n▸ {step}")
    r = subprocess.run(cmd, cwd=str(cwd or RICE), capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    out = (r.stdout or "") + (r.stderr or "")
    if r.returncode != 0:
        print(out.strip()[-1800:])
        raise SystemExit(f"✗ {step} 失败")
    for line in out.strip().splitlines()[-4:]:
        print("   " + line)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--label", required=True)
    a = ap.parse_args()
    d = a.date
    d8 = d.replace("-", "")

    # 1) 分 K（含各层）
    orders = json.loads((V / "data" / f"orders_chart_{d}.json").read_text(encoding="utf-8"))
    mf = V / "data" / f"master_fills_{d}.json"
    cmd = [sys.executable, str(T / "make_kline_minute.py"), "--date", d, "--freq", "5",
           "--out", f"kc50_m5_{d8}.png",
           "--orders", str(V / "data" / f"orders_chart_{d}.json"),
           "--state", "filled",
           "--emit-coords", str(V / "data" / f"kline_coords_{d}.json"),
           "--layers"]
    if mf.exists() and json.loads(mf.read_text(encoding="utf-8")):
        cmd += ["--master-fills", str(mf),
                "--emit-marks", str(V / "data" / f"master_marks_{d}.json")]
    run("画分K", cmd)

    # 2) 日 K（不含成本线）+ 封面底图
    run("画日K", [sys.executable, str(T / "make_daily_chart.py"), "--date", d, "--days", "20",
               "--out", str(V / "assets" / "prop" / "daily_20.png")])
    run("画封面底图", [sys.executable, str(T / "make_daily_chart.py"), "--date", d, "--days", "20",
                 "--bare", "--out", str(V / "assets" / "prop" / f"daily_bg_{d8}.png")])

    # 3) 台本 → 配音 → 时间轴 → 编译 → 质检
    run("装配台本", [sys.executable, str(T / "make_script.py"),
                 "--decisions", str(V / "data" / f"decisions_{d}.json"),
                 "--facts", str(V / "data" / f"facts_{d}.json"),
                 "--date", d, "--label", a.label])
    # 计划图（明日挂单叠在日 K 上）：这一期她最后那一段说的就是明天
    dec = json.loads((V / "data" / f"decisions_{d}.json").read_text(encoding="utf-8"))
    po = dec.get("orders") or []
    if po:
        pj = V / "data" / f"plan_orders_{d}.json"
        pj.write_text(json.dumps([{"price": o.get("price"), "side": o.get("side"),
                                   "lots": o.get("lots")} for o in po],
                                 ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
        run("画日K·明日挂单", [sys.executable, str(T / "make_daily_chart.py"), "--date", d,
                         "--days", "20", "--orders", str(pj),
                         "--out", str(V / "assets" / "prop" / "daily_20_plan.png")])
        run("重装台本", [sys.executable, str(T / "make_script.py"),
                     "--decisions", str(V / "data" / f"decisions_{d}.json"),
                     "--facts", str(V / "data" / f"facts_{d}.json"),
                     "--date", d, "--label", a.label])
    run("配音", [sys.executable, str(T / "tts.py")], cwd=V)
    run("时间轴", [sys.executable, str(T / "timing.py")], cwd=V)
    run("编译页面", [sys.executable, str(T / "build_episode.py"),
                 str(V / "script.json"), str(V / "index.html")], cwd=V)
    run("结构质检", [sys.executable, str(T / "check_episode.py"), "--root", str(V)], cwd=V)
    sc = json.loads((V / "script.json").read_text(encoding="utf-8"))
    print(f"\n✓ {d} 就绪：{len(sc['beats'])} 段 / {sc['total']}s / 标题「{sc.get('title')}」")


if __name__ == "__main__":
    main()
