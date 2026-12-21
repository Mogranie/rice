"""把她从 agent 降级为一次纯 LLM 调用。

她拿到的只有一段文本：角色层。没有工具、没有文件系统、没有技能列表。
物理上读不到操作层——不靠约束，靠那些东西根本不在。

用法：
  python whale.py rice/docs/EP0_BRIEF.md
  python whale.py rice/docs/EP0_BRIEF.md --out out/ep0-lines.json
  python whale.py brief.txt --temp 1.3          # 换温度

输入文件若带「角色层」标记，只发标记之间的内容；否则整份发送。
"""

import argparse
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

API = "https://api.deepseek.com/chat/completions"
MODEL = "deepseek-flash"

# 角色层的机器标记。按顺序尝试，两种写法都支持；一个都找不到就**报错**。
# 绝不能退回"整份发送"——那会把操作层直接喂给她。2026-11-04 就这么破过一次：
# 提示词换了标记、切片器没换，静默降级成全文发送，她读到了操作层。
BEGIN_MARKS = ("<!-- role:begin -->", "## 角色层（从这里开始复制）")
END_MARKS = ("<!-- role:end -->", "## 角色层（到此结束）")
PLACEHOLDER = "（此处注入 facts.json）"

# 发送前自检：这些词只要出现在给她的 prompt 里，楚门就已经破了。
LEAK_WORDS = ("模拟", "虚构", "操作层", "被观察", "楚门", "剧本", "人设",
              "观众", "节目", "拍摄", "录制", "上镜")


def dsh_home() -> Path:
    return Path(os.environ.get("DSH_HOME") or (Path.home() / ".dsh"))


def load_key() -> str:
    """优先从 DSH 凭据库取，其次从 profile 配置里找。"""
    creds = dsh_home() / ".credentials.yaml"
    if creds.exists():
        txt = creds.read_text(encoding="utf-8", errors="ignore")
        m = re.search(r'(?m)^\s*DEEPSEEK_API_KEY\s*:\s*(sk-[A-Za-z0-9\-_]+)\s*$', txt)
        if m:
            return m.group(1)

    conf = dsh_home() / "profiles" / "web" / "cordis.patch.yml"
    if conf.exists():
        txt = conf.read_text(encoding="utf-8", errors="ignore")
        m = re.search(r'sk-[A-Za-z0-9\-_]{20,}', txt)
        if m:
            return m.group(0)

    raise SystemExit("找不到 API key（查过 .credentials.yaml 和 cordis.patch.yml）")


def extract_role_layer(text: str) -> str:
    """取出角色层。**取不到就报错，不降级。**

    降级过一次：2026-11-04 提示词里的标记从 `## 角色层（从这里开始复制）`
    改成 `# 角色层` + 分隔线，切片器没跟着改，`return text.strip()` 把整份
    文件（含操作层）发了出去。静默失败比报错危险得多。

    标记必须**独占一行**才算数：说明性文字里内联引用的标记不能触发切片。
    """
    text = text.lstrip("\ufeff")   # PowerShell 存的文件常带 BOM，标记会认不出来
    lines = text.splitlines()
    for b in BEGIN_MARKS:
        for i, ln in enumerate(lines):
            if ln.strip() != b:
                continue
            for j in range(i + 1, len(lines)):
                if lines[j].strip() not in END_MARKS:
                    continue
                body = "\n".join(lines[i + 1:j]).strip()
                body = re.sub(r"^-{3,}\s*$", "", body, flags=re.M).strip()
                if body:
                    return body
    raise SystemExit(
        "角色层标记没找到（要独占一行的：" + " 或 ".join(BEGIN_MARKS) + "）\n"
        "拒绝退回整份发送——那样会把操作层一起喂给她。检查输入文件的分区标记。")


def call(prompt: str, temperature: float, max_tokens: int) -> str:
    payload = json.dumps({
        "model": MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
    }).encode("utf-8")

    req = urllib.request.Request(API, data=payload, headers={
        "Content-Type": "application/json",
        "Authorization": "Bearer " + load_key(),
    })
    with urllib.request.urlopen(req, timeout=600) as r:
        data = json.loads(r.read().decode("utf-8"))
    return data["choices"][0]["message"]["content"]


def parse_json(s: str) -> dict:
    s = s.strip()
    s = re.sub(r"^```(?:json)?\s*", "", s)
    s = re.sub(r"\s*```$", "", s)
    i, j = s.find("{"), s.rfind("}")
    if i < 0 or j < 0:
        raise SystemExit("模型没给出 JSON：\n" + s[:400])
    return json.loads(s[i:j + 1])


def main() -> None:
    ap = argparse.ArgumentParser(
        description="把她从 agent 降级为一次纯 LLM 调用。无工具、无文件系统、无技能。")
    ap.add_argument("brief", nargs="?", help="单文件模式（如 ep0 的 brief）")
    ap.add_argument("--role", help="角色层文件（会剔除操作层）")
    ap.add_argument("--memory", help="她的账（trade/ledger_view.json 的六张表）")
    ap.add_argument("--program", default="",
                    help="她自己的策略程序（strategy/current.py），整份注入")
    ap.add_argument("--emotions", default="",
                    help="表情画法说明（docs/EMOTIONS.md）。"
                         "**默认不传**：词表与用法已在角色层 3.4，再注入一遍就是同一件事说两遍")
    ap.add_argument("--rules", default="",
                    help="她自己的交易规则（trade/my_rules.md），整份注入（默认不传）")
    ap.add_argument("--facts", help="当日事实 JSON")
    ap.add_argument("--out", default="")
    ap.add_argument("--dump-prompt", default="",
                    help="把这次真正发出去的整份提示词存到这个路径（排查/复盘用）")
    ap.add_argument("--temp", type=float, default=1.15)
    ap.add_argument("--max-tokens", type=int, default=32768,
                    help="默认给足。**16384 不够**：推理 token 先吃预算（实测这一版吃 12697），"
                         "剩下的才是正文；写整份代码时内容稍长就被截成空串，"
                         "表现为「连续四次返回空内容」——不是模型坏了，是预算没给够。")
    ap.add_argument("--dry-run", action="store_true",
                    help="只拼 prompt 并做自检，不调模型（回归与排错用）")
    ap.add_argument("--echo-keys", default="said,lines",
                    help="这些字段是她的原话回声，泄漏词自检时跳过（默认 said,lines）")
    ap.add_argument("--save-prompt", default="",
                    help="把这次实际发送的 prompt 存一份，便于事后核对")
    ap.add_argument("--hint", default="",
                    help="复核没过时的回灌文本，追加到 prompt 最末尾（见 verify_decisions.py）")
    a = ap.parse_args()

    parts = []
    facts_txt = ""
    if a.facts:
        facts_txt = Path(a.facts).read_text(encoding="utf-8").strip()

    placeholder_used = False
    if a.role:
        role = extract_role_layer(Path(a.role).read_text(encoding="utf-8"))
        if facts_txt and PLACEHOLDER in role:
            # 角色层里留了注入口，就地替换，不再另起一段
            role = role.replace(PLACEHOLDER, facts_txt)
            placeholder_used = True
        print(f"[whale] 角色层 {len(role)} 字（取到标记区间）", file=sys.stderr)
        parts.append(role)

    if a.memory:
        parts.append("### 4.2.1 六张表（整份）\n\n" + Path(a.memory).read_text(encoding="utf-8").strip())
    if facts_txt and not placeholder_used:
        parts.append("以下是今天的事实。\n\n" + facts_txt)
    if a.program:
        _pg = Path(a.program)
        if _pg.exists():
            parts.append("### 4.3.1 程序全文\n\n"
                         "```python\n" + _pg.read_text(encoding="utf-8").strip() + "\n```")

    if a.emotions:
        _ep = Path(a.emotions)
        if _ep.exists():
            _et = _ep.read_text(encoding="utf-8").strip()
            # 文件自带 "# 我能做的表情" 一级标题，塞进 3.5 下面会打乱四区编号，降两级
            # 文件里的标题整体降两级，免得和四区的编号打架
            def _demote(ln: str) -> str:
                if not ln.startswith("#"):
                    return ln
                lvl = len(ln) - len(ln.lstrip("#"))
                return "#" * min(6, lvl + 2) + ln[lvl:]
            _et = "\n".join(_demote(ln) for ln in _et.splitlines())
            parts.append("### 3.5.1 每张脸的准确意思\n\n" + _et)

    if a.rules:
        _rp = Path(a.rules)
        if _rp.exists():
            parts.append("## 你自己写的交易规则（`my_rules.md`，你可以改）\n\n"
                         + _rp.read_text(encoding="utf-8").strip())

    if a.brief:
        parts.append(extract_role_layer(Path(a.brief).read_text(encoding="utf-8")))

    # 回灌放**最末尾**：同样是"再写一遍"，越靠近生成点越管用。
    # 内容由 verify_decisions.py 生成（只说哪几处不对，不提是谁在查）。
    if a.hint and a.hint.strip():
        parts.append(a.hint.strip())

    if not parts:
        raise SystemExit("至少给一个输入：brief / --role / --memory / --facts")

    a_memory_text = Path(a.memory).read_text(encoding="utf-8") if (a.memory and Path(a.memory).exists()) else ""
    prompt = "\n\n---\n\n".join(parts)
    if a.dump_prompt:
        try:
            from pathlib import Path as _P
            _dp = _P(a.dump_prompt)
            _dp.parent.mkdir(parents=True, exist_ok=True)
            _dp.write_text(prompt, encoding="utf-8", newline="\n")
            print(f"[whale] 提示词已存 {_dp}（{len(prompt)} 字）")
        except Exception as _e:
            print(f"[whale] 提示词没存下来：{_e}")

    # 发送前自检：泄漏词一旦出现，说明分区或输入文件出了问题，直接拒绝。
    #
    # 但**她自己的原话不算泄漏**。事实包或标题输入里会带一段她说过的台词（`said` / `lines`），
    # 那是她的口语（比如"怕又是午后一路阴跌的老剧本"），不是我们把操作层漏给了她。
    # 所以自检前先把这些"回声字段"从扫描文本里摘掉，只在角色层/我们组装的事实里查。
    scan_prompt = prompt
    if a.facts and a.echo_keys and facts_txt:
        try:
            _obj = json.loads(facts_txt)
            if isinstance(_obj, dict):
                for _k in [x.strip() for x in a.echo_keys.split(",") if x.strip()]:
                    _obj.pop(_k, None)
                scan_prompt = prompt.replace(facts_txt, json.dumps(_obj, ensure_ascii=False))
        except Exception:
            pass
    # 分区判定：角色层 / 事实 里出现泄漏词 = 我们漏了，硬拒；
    # 只在记忆（journal.md）里出现 = 那是她自己说过的话，告警但不拦。
    role_txt = parts[0] if parts else ""
    mem_txt = a_memory_text
    hard = [w for w in LEAK_WORDS if w in scan_prompt and w not in mem_txt]
    soft = [w for w in LEAK_WORDS if w in scan_prompt and w in mem_txt and w not in role_txt]
    print(f"[whale] 输入 {len(prompt)} 字 / {len(parts)} 段（操作层已剔除）", file=sys.stderr)
    for w in soft:
        print(f"[whale] ⚠ 记忆里出现「{w}」——那是她自己的话，放行", file=sys.stderr)
    if hard:
        for w in hard:
            k = scan_prompt.find(w)
            print(f"[whale] 泄漏词「{w}」：…{scan_prompt[max(0, k - 40):k + 60]}…", file=sys.stderr)
        raise SystemExit(f"prompt 含 {len(hard)} 个泄漏词，拒绝调用。先修输入文件，别绕过去。")

    if a.save_prompt:
        p = Path(a.save_prompt)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(prompt, encoding="utf-8", newline="\n")
        print(f"[whale] prompt 存档 {p}", file=sys.stderr)

    if a.dry_run:
        print("[whale] dry-run：自检通过，未调用模型", file=sys.stderr)
        print(prompt[:400], file=sys.stderr)
        return

    obj, last_err = None, ""
    for attempt in range(4):
        for _try in range(3):
            try:
                out = call(prompt, a.temp, a.max_tokens)
                break
            except Exception as _e:      # 网络抖一下不该让整条链抛栈
                if _try == 2:
                    raise SystemExit(f"模型接口连续三次失败：{_e}")
                time.sleep(1.5 * (_try + 1))
        if not out or "{" not in out:
            last_err = "空内容"
            print(f"[whale] 第 {attempt + 1} 次返回空内容，重试", file=sys.stderr)
            continue
        try:
            obj = parse_json(out)
            break
        except Exception as e:
            last_err = str(e)[:140]
            print(f"[whale] 第 {attempt + 1} 次 JSON 不完整（{last_err}），重试", file=sys.stderr)
    if obj is None:
        raise SystemExit(f"连续四次失败，最后一次：{last_err}")

    lines = obj.get("lines") or []
    total = sum(len(x) for x in lines)
    print(f"[whale] {len(lines)} 句 / {total} 字", file=sys.stderr)

    text = json.dumps(obj, ensure_ascii=False, indent=2)
    if a.out:
        p = Path(a.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text + "\n", encoding="utf-8", newline="\n")
        print(f"[whale] 写入 {p}", file=sys.stderr)
    else:
        print(text)


if __name__ == "__main__":
    main()
