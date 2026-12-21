"""定时任务入口：跑当天日更，日志按日期落到 logs/。

为什么要有这一层：
- 计划任务直接调 python 会丢掉日志；出了错第二天才知道，而且没有现场。
- 交易日阀门不在这里——它在 `run_daily.py --skip-if-closed` 里，
  用行情判断"今天开没开市"，所以这里只管日志和退出码。

用法：
  python run_task.py                # 今天
  python run_task.py --date 2026-11-07   # 指定日期（测阀门用）
"""

import argparse
import datetime as dt
import subprocess
import sys
from pathlib import Path

RICE = Path(__file__).resolve().parent
LOGS = RICE / "logs"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="today", help="默认今天")
    ap.add_argument("--temp", default="1.05")
    a = ap.parse_args()

    d = dt.date.today().isoformat() if a.date == "today" else a.date
    LOGS.mkdir(exist_ok=True)
    log = LOGS / f"daily-{d}.log"

    with log.open("a", encoding="utf-8", newline="\n") as f:
        f.write(f"\n===== {dt.datetime.now():%Y-%m-%d %H:%M:%S} 开始 {d} =====\n")
        f.flush()
        r = subprocess.run(
            [sys.executable, str(RICE / "run_daily.py"),
             "--date", d, "--skip-if-closed", "--temp", a.temp],
            cwd=str(RICE), stdout=f, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace")
        f.write(f"===== 退出码 {r.returncode} =====\n")

    print(f"日志 {log}｜退出码 {r.returncode}")
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
