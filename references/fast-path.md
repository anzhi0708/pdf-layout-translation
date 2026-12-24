# 分批翻译和恢复

Python 3.11+，依赖与 [基础命令](workflow.md) 相同。以下用 python 指代技能环境的解释器，脚本路径从技能目录解析，输入、字体和工作目录请使用实际绝对路径。工作目录包含原文、译文和本机路径，单任务单写入者，勿提交到公共仓库。

## 第一次执行

Windows PowerShell 示例，先将 $src、$work、$font 分别设为原件路径、新工作目录路径和可嵌入的目标字体路径。已有环境可直接使用。

```powershell
$s = "$HOME/.agents/skills/pdf-layout-translation"
$py = "$s/.venv/Scripts/python.exe"
$f = "$s/scripts/flow.py"
& $py -X utf8 $f init $work $src --scope han --limit 12
```

- 中文原件可用 han，仅筛出含汉字的原生文本行。多语原件或其他语种默认 all。另查被筛掉的外文、标点、符号、书签和图注。
- init 生成 layout.json、review.json 和 state.json。已有 inspect 结果可用 --layout old.json 核对行号一致性。复杂矢量页表格检测超时，改用新目录加 --no-tables，稍后单独复核表格。
- 第一批直接写 UTF-8 JSON 对象，例如 `{"p1-1":"제어기","p1-2":null}`。仅使用返回的代表 ID。null 明确保留原文，待定行先省略。数字及符号需核对，数字变化会拒绝整批。重复内容自动复用，必须检查不同上下文。

```sh
python scripts/flow.py apply work batch01.json --limit 12
python scripts/flow.py draft work v01 --font regular.ttf
python scripts/flow.py next work --limit 12
python scripts/flow.py page work 2
```

apply 原子保存并直接返回下一批，正常连续工作无需重复 next。上下文压缩后先 next，重复 init 同源同范围也可恢复。修改既有选择用 apply 加 --replace。进度按已决定的唯一行计算，包含保留项。用 page 按页看坐标、表格、图片区域、特殊行和上下文。多行先整段理解，再按语义分配。

## 从样稿到候选稿

每次使用新标签。v01/report.json 记录 pending、deferred 和实际计划数。草稿保留未答和放不下的源行。无可用译文或布局安全检查失败时不会生成 PDF。自动表格框只用于能定位到单一行的单元格。检查跨行、误检和对齐。

用 UTF-8 overrides.json 单独调整具体出现位置，内容遵循 [清单格式](workflow.md)，省略 sha256。每项完整替换该行编辑，null 恢复原文。覆盖不会消除待答状态。合并段落时先对涉及行显式作决定，再按清单规则处理，逐项核对数字。后续每次重建都传同一份累计修订。

```json
{"edits":{"p1-1":{"text":"디스플레이 컨트롤러","box":[40,32,380,69]}},"metadata":{"title":"제품 정보"}}
```

```sh
python scripts/flow.py draft work v02 --font regular.ttf --overrides overrides.json --strict
python scripts/layout.py verify source.pdf work/v02/plan.json work/v02/candidate.pdf
python scripts/layout.py render source.pdf work/before --dpi 144
python scripts/layout.py render work/v02/candidate.pdf work/after --dpi 144
```

--strict 拦截待答或排版延期行。它无法判定语义、漏译、图内字或视觉质量。按 [验收要求](quality.md) 对照所有页面，并对最终命名的文件再次 verify。

## 视觉能力与裁图

有原生看图工具时执行 `python scripts/flow.py probe work`，让该工具打开 probe.png，把看到的六位字符作为 probe work 的末尾参数提交一次。无工具可直接执行 `python scripts/flow.py probe work unavailable`。失败或无法读图时记录人工复核，继续文本处理。通过探测也仍需逐页验收。

```sh
python scripts/flow.py crop source.pdf part.png --page 2 --unit pt --box 10 20 180 90
python scripts/flow.py crop source.pdf detail.png --page 2 --unit px --raster-size 1190 1684 --box 20 40 360 180
python scripts/flow.py crop work/after/page-002.png label.png --unit px --box 20 40 360 180
```

矩形依次为左、上、右、下，原点在可见页左上角。PDF 默认使用点，像素换算须提供对应整页图的实际宽高。旋转页先核对方向。超出边缘自动截取，完全越界则报错。输出为新 PNG，默认 144 DPI，使用 PyMuPDF，无需 Pillow。
