# 科技战士鲸鱼娘 · 立绘生成手册

目标：用免费额度生成一套风格统一的 Q 版立绘（1 张锚图 + 6 表情 + 4 动作）。

参考图：`assets/ref/ref_fullbody.png`（定型的鲸鱼娘立绘，作为**形态参考**，不是要复制它）

---

## 0. 先明白三件事

1. **锚图必须表情中性。** 如果锚图是笑的，后面所有派生都会带着那个笑，表情就废了。
2. **一次只改一个变量。** 要"不爽"就只改表情，词语其他部分一个字都不要动。
3. **参考强度 0.4–0.6。** 太高会像原图的复制品，太低会变成另一个角色。目标是"一看是同一个物种，但细节是我们的"。

---

## 1. 生成锚图（这一步决定成败，值得抽 20 张）

工具：**即梦 AI**（中文、有参考图功能、免费额度够）或 **Gemini / Nano Banana**（一致性最强，需网络条件）。

操作：
1. 上传 `ref_fullbody.png` 作为参考图
2. 粘贴下面提示词
3. 出图后按第 2 节的 5 条标准挑一张

### 中文提示词（可直接粘）

```
Q版卡通立绘，单个角色，半身，正面偏右侧四分之三视角。
一只蓝色鲸鱼娘：渐变蓝长发（发根深、发梢浅）、头顶一根呆毛、耳侧是一对鲸鱼鳍、身后有一条蓝灰色鲸尾、蓝色大眼睛。
穿蓝白女仆裙：白色荷叶边围裙、藏青色裙身、白色袖口，围裙下摆有一个小鲸鱼刺绣。
赛璐璐上色、粗描边、扁平色块、简洁高光，干净的二次元Q版风格。
表情中性，嘴巴微张。纯白色背景，居中构图，画面里不要文字、不要水印、不要背景元素、不要其他角色。
```

### 英文提示词（多数工具对英文更准，优先用这条）

```
chibi anime character, single character, half-body, 3/4 front view, centered.
A blue whale girl: gradient blue long hair (dark roots, light tips), one ahoge cowlick on top, whale fins as ears, a blue-grey whale tail behind, big blue eyes.
Wearing a blue-and-white maid dress: white frilly apron, navy blue skirt, white cuffs, a tiny whale embroidery on the apron hem.
Cel-shaded coloring, thick clean outlines, flat colors, simple highlights, clean cute chibi style.
Neutral expression, mouth slightly open. Pure white background, no text, no watermark, no background objects, no other characters.
```

### 反向词（有就填，没有就跳过）

```
文字, 水印, 签名, 多个角色, 复杂背景, 写实, 3D渲染, 厚涂, 强烈阴影, 手部畸形, 六根手指, 全身
```

---

## 2. 挑锚图的 5 条标准（按顺序筛）

| # | 标准 | 为什么 |
|---|---|---|
| 1 | **四个识别符齐全**：渐变蓝长发 / 呆毛 / 鲸鳍耳 / 鲸尾 | 少一个就不像她了 |
| 2 | **半身、留白够** | 我要在画面上做位移和缩放，太满会撞边 |
| 3 | **描边干净** | 缩到 300px 宽还认得出，才算能用 |
| 4 | **表情中性** | 见第 0 节 |
| 5 | **别出现手，或手很简化** | Q 版的手最容易被画崩，先不要手 |

---

## 3. 派生 6 个表情（以锚图为参考，强度 0.5–0.7）

把锚图作为参考图，**其余提示词与锚图完全一致**，只替换最后那句表情描述：

| 用途 | 表情描述（替换用） |
|---|---|
| `neutral` | `Neutral expression, mouth slightly open.`（就是锚图本体） |
| `smug` 得意 | `Smug confident grin, half-lidded eyes, one eyebrow raised.` |
| `annoyed` 不爽 | `Annoyed pouting face, frowning, cheeks puffed.` |
| `shock` 惊讶 | `Shocked wide eyes, mouth open, a small sweat drop.` |
| `tired` 疲惫 | `Tired half-closed eyes with slight dark circles, slumped.` |
| `focus` 认真 | `Focused serious expression, brows slightly knit, staring at viewer.` |

---

## 4. 派生 4 个动作（同样只改最后一句）

| 用途 | 动作描述（替换用） |
|---|---|
| `bowl` 端饭盆 | `Holding an aluminum rice bowl with both hands, looking at the bowl.` |
| `chart` 看盘 | `Side view, one hand on chin, staring at a faint blue ascending chart beside her.` |
| `shrug` 摊手 | `Shrugging with both palms up, confused expression.` |
| `wave` 挥手 | `Waving one hand in greeting, smiling gently.` |

---

## 5. 交付给我

存到：`D:\deepseek_workspace\money\video\ep0\assets\char\`

| 文件名 | 内容 |
|---|---|
| `neutral.png` | 锚图 |
| `smug.png` `annoyed.png` `shock.png` `tired.png` `focus.png` | 6 表情 |
| `bowl.png` `chart.png` `shrug.png` `wave.png` | 4 动作 |

要求：
- **PNG**，尺寸不限（≥1024 最好）
- **纯白或纯色背景就行**，不需要透明——抠图我在本地做，比生成模型出透明底干净得多
- 构图尽量一致（同一位置、同一比例），不一致我逐张对齐也行，但一致能省我半天

---

## 6. 后面的事我来做

1. 批量抠背景 → 统一画布对齐
2. 切成"身体 / 眼 / 嘴"三层（用 PS 级的相近色分割，能做，但精度有限）
3. 接进 HyperFrames，做眨眼、呼吸、入场位移
4. 之后每期片子直接用，不再新增美术成本

**只有一件事需要你判断**：如果第 1 步生成的图"太像原图"，告诉我，我把参考强度降下来重来。我们要的是同一个物种，不是同一张画。

---

## 7. 增补：`sad` / `determined`（2026-11-05，她自己提的）

她说现有的 10 张覆盖不了两种心情，原话：

> **sad** —— 送别和心酸；每天开场"主人目前仍没有回来"；每天"如果主人还在的话"开头。
> 那是怀念，不是摊手不解。
> **determined** —— "我不相信主人就这么走了……早晚能把那个爱笑的主人找回来"。
> 倔强、不肯认输、带一点悲壮，不是得意。

生成方式**和前面完全一样**：拿 `ref_fullbody.png`（或 `neutral.png`）当参考图，强度 0.5–0.7，
其余提示词一个字不改，只替换最后那句：

| 文件名 | 表情/动作描述（替换用） |
|---|---|
| `sad.png` | `Shoulders slightly slumped, eyes downcast and wet, mouth turned down, quiet sadness without crying.` |
| `determined.png` | `Chin up, brows slightly furrowed, eyes firm and a little wet, mouth pressed into a resolute line, sad but refusing to give up.` |

放到位之后，在 `make_script.py` 的 `EMOTION` 里把对应段改过去即可（表在文件开头）。

她同时说这两张基本用不上：**`chart`（零次）** 和 **`bowl`（只在第一天用过两次）**——
"chart 默认上涨，跟下跌复盘经常对不上；bowl 像吃饭梗，承载不了送别和托付"。

---

## 8. `sad` 重画（v2）：构图不变，把表情夸张

第一版的问题是**脸太小**——1080p 里她的头只有约 100px，眼泪、下垂的嘴角全糊了。

**不能改成近景特写**：其余十张都是全身站姿，一张近景混进去，整套立绘就散了。
所以走另一条路——**构图一字不动，把表情画到夸张**：泪更大、嘴角更垮、眉毛更塌。

| 文件名 | 提示词最后一句（替换用） |
|---|---|
| `sad.png` | `Exaggerated sad expression, thick single tear rolling down one cheek, mouth corners strongly turned down, inner brows raised high, eyes glossy and half-lidded, cheeks slightly puffed — full body standing pose, same framing and pose as the reference image.` |

要守住的：

- **构图、姿势、服装、比例全部和参考图一致**（全身站姿，居中，白底）——只改脸；
- 表情要**比写实更过头一点**：小图里才看得出；
- 不要额外的眼泪特效、不要发光、不要特写。
- 出图后跑 `python video/tools/import_char.py --in art/sad.png --name sad`（自动去白底、清水印、缩 1024）。

> 判断标准：把成图缩到 100px 高再看一眼——**还能看出她在难过，这张就对了**。
