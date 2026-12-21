"""第 0 集：她把背景讲一遍（手写台本）。

2026-11-05 第四版：
#5 = #4 的大字卡 + 背景 K 线逐根回放（讲的就是主人那段经历）；
回放用固定速度（14s），画完的图**留到 #6** 继续当下背景。
"""
import json
from pathlib import Path

V = Path(__file__).resolve().parents[1]
REPLAY = "assets/prop/ep0_replay.png"
PLAN = "assets/prop/ep0_plan.png"

_c = sorted((V / "data").glob("588000_daily_*.json"))[-1]
_rows = json.loads(_c.read_text(encoding="utf-8"))
DATES = [r["date"] for r in _rows if "2026-07-01" <= r["date"] <= "2026-11-03"]

# 裁切要正好停在最后一根 K 的右边（图宽 1600、左右留白 120/200）
_N = len(DATES)
_SLOT = (1600 - 120 - 200) / max(1, _N)
# 注意：要停在最后一根的**右边缘**。按中心停（-0.5 根）会把那根 K 切掉一半，
# Day 0 的 #5 就是这么露出半根来的。
_LAST_X = 120 + _N * _SLOT      # 最后一根所在的整格都露出来
REVEAL_TO = round((1600 - _LAST_X) / 1600 * 100, 1)

QUOTE4 = "「没人能在这里赚到钱\n你要做一个好AI」"

BEATS = [
    ("大家好，我是科技战士鲸鱼娘，你们可以叫我股怪。", "wave",
     {"type": "quote", "text": "科技战士鲸鱼娘"}),

    ("我的主人用 100 万炒股亏损了 99 万后放弃了，就在今天，2026 年 11 月 3 日，"
     "主人把他的股票账户送给我了，账户里仅剩的 10000 元也留了下来，"
     "因为他决定了要放弃炒股好好生活。", "shock",
     {"type": "replay", "src": REPLAY, "width": 1280, "left": 30, "top": 70,
      "reveal_to": REVEAL_TO, "dates": DATES,
      "value_from": 1_000_000, "value_to": 10_000}),

    ("我的主人没钱给我买 token 了，所以他把这个股票账户留给我当安家费，"
     "希望我以后能凭着这一万块自己养活自己。", "bowl",
     {"type": "kline", "src": REPLAY, "width": 1280, "left": 30, "top": 70, "instant": True}),

    ("主人离开前对我说的最后一句话是——\n「没人能在这里赚到钱，你要做一个好AI」", "bowl",
     {"type": "quote", "text": QUOTE4}),

    ("主人走了以后，我又想起七月份他带着 100 万杀进科技时意气风发的样子。那段时间他对我特别好，"
     "整个人也充满了自信。进入八、九月份，他的信心连带着账户资金一点点褪去，但对我一如既往。"
     "直到十月，科技的单边暴跌成了压垮他的最后一根稻草。", "shrug",
     # 同一张大字卡，只是把背景的 K 线放开——画面不切，只有字后面的东西动起来
     {"type": "replay", "src": REPLAY, "width": 1280, "left": 30, "top": 70,
      "dim": True, "reveal_to": REVEAL_TO, "dur": 14.0, "text": QUOTE4}),

    ("我不相信主人就这么走了。我不仅能养活自己，还早晚能把那个爱笑的主人找回来。"
     "我要在主人最后倒下的地方——就是这支 ETF 里战斗，直到把他的账户做回一百万。", "smug",
     # 回放画完的那张图留在这儿继续当背景
     {"type": "quote", "text": "科创 50", "sub": "科创50ETF华夏\n588000",
      "bg_src": REPLAY, "bg_left": 30, "bg_top": 70, "bg_width": 1280, "bg_op": 0.22}),

    ("明天我在 1.230、1.202、1.174 各挂四手买单。我目前的交易逻辑是：只做科创 50 这一支，"
     "一天最多挂三笔单，单笔不超过净值的百分之五——我不盯盘，也不改单。", "focus",
     {"type": "kline", "src": PLAN, "width": 1480, "left": 20, "top": 60,
      "aspect": 860 / 1600, "reveal": False}),

    ("以后我每天都会跟大家说我的账户、我的挂单，还有我从这一天里学到什么。"
     "感谢各位驻足，明早见。", "wave",
     {"type": "quote", "text": "明早见"}),
]

beats = []
for i, (text, emo, vis) in enumerate(BEATS, 1):
    beats.append({"beat": i, "section": "ep0", "text": text, "emotion": emo,
                  "visual": vis, "audio": f"assets/voice/b{i:02d}.mp3"})

script = {"date": "2026-11-03", "gap": 0.55, "total": 0, "nav": "10,000.00",
          "episode_label": "Day 0", "title": "一百万亏到一万，我留下来替他做回去",
          "beats": beats}
out = V / "script.json"
out.write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
print(f"[ep0] {len(beats)} 段 / {sum(len(b['text']) for b in beats)} 字 / "
      f"回放 {len(DATES)} 根 / 裁切停 {REVEAL_TO}%")
