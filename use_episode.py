"""切换到某一期的产物，并把整条视频链重跑一遍。

为什么要这个：`tts.py` 会把 b01..bNN 写到**同一个目录**。上一期渲完再去跑下一期，
配音文件就被覆盖了；这时如果只拷 script.json + index.html 就去渲染，
画面是这一期的、声音是上一期的——而 check_episode 查不出来（它比的是字幕与台本）。

用法：
  python use_episode.py day0
  python use_episode.py 2026-11-03
  python use_episode.py day0 --render          # 明确要成品时才加
"""

# 用途：把某一期的产物切回来并整链重跑（会切到那天的 decisions/facts）。
# 与 run_daily 的分工：run_daily 只做"当天的新片"，历史期一律走这里。

import argparse
import subprocess
import sys
from pathlib import Path

R = Path(__file__).resolve().parent
V = R / "video"
T = V / "tools"


def run(step, cmd, cwd=None):
    print(f"\n▸ {step}")
    r = subprocess.run(cmd, cwd=str(cwd or V), capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    out = (r.stdout or "") + (r.stderr or "")
    if r.returncode != 0:
        print(out.strip()[-1500:])
        raise SystemExit(f"✗ {step} 失败")
    for line in out.strip().splitlines()[-3:]:
        print("   " + line)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("episode")
    ap.add_argument("--render", action="store_true", help="明确要成品时才加")
    a = ap.parse_args()

    ep = V / "episodes" / a.episode
    if not (ep / "script.json").exists():
        raise SystemExit(f"找不到 {ep}/script.json")

    for name in ("script.json", "index.html"):
        src = ep / name
        if src.exists():
            (V / name).write_bytes(src.read_bytes())
            print(f"同步 {name}")

    # 关键：配音必须跟着台本重生成，否则会拿上一期的声音
    run("配音", [sys.executable, str(T / "tts.py")])
    run("时间轴", [sys.executable, str(T / "timing.py")])
    run("重排页面时间", [sys.executable, str(T / "retime.py")])
    run("结构质检", [sys.executable, str(T / "check_episode.py"), "--root", str(V)])

    (ep / "script.json").write_bytes((V / "script.json").read_bytes())
    (ep / "index.html").write_bytes((V / "index.html").read_bytes())

    if not a.render:
        print("\n（未加 --render，不渲染）")
        return

    launcher = (Path.home() / ".dsh" / "profiles" / "web" / "node_modules" /
                "dsh-hyperframes" / "skills" / "hyperframes" / "scripts" / "plugin-cli.mjs")
    run("渲染", ["node", str(launcher), "render"])


if __name__ == "__main__":
    main()
