# 表格、图内文字和版本复核

从技能目录运行示例，工作路径换成绝对路径。脚本沿用已有 PyMuPDF 环境。输出路径须为新文件。使用同一版解析器和同一原件，所有页号从 1 开始。

## 1. 正文与表格

先检查修改记录、最密集的参数表和最长的段落。从源行首字到单元格左边界量出缩进。项目符号也是文字，符号本身和续行都应留在格内。逐列对照日期、版本号、引脚和对应描述。段落先按语义合并，再决定换行。正文行距先参照原件的相邻基线和字号，空间不足时优先精简、调整断行或重排相邻段落。避免通过过度缩小字号换取行距。

flow.py draft 自动从横竖矢量线和窄填充矩形推断四边封闭的单元格。左右各留 3 pt，上下各留 1 pt。多条源行保留各自的纵向区间。无框表、断线、合并表头、竖排和复杂背景须人工确认。必要时用 --overrides 指定更精确的框。

- 多行正文默认基线间距为字号的 1.55 倍，识别出的表格内为 1.4 倍。按字体高度取较大值。行级编辑可设 `"leading":1.6`，范围 1 到 3。单行之间的距离由各自的 box 决定。
- 在 flow 的 overrides 或图片标签中设 `"wrap":true` 可按空格折行，保留显式换行。长型号和无空格文本须另外安排。layout.py 原始清单使用显式换行。重排同一段时核对数字与单位是否仍相邻。
- 对已有 layout.py 清单，先生成调整后的副本并重建。refine 约束文字框、补充行距，保留显式行距。必要时用 --padding 和 --leading 调整。它不修改译文。

```sh
python scripts/review.py refine source.pdf plan.json adjusted.json
python scripts/layout.py build source.pdf adjusted.json candidate.pdf --font regular.ttf --bold bold.ttf
python scripts/layout.py verify source.pdf adjusted.json candidate.pdf
```

相邻多行正文若同栏同样式且未显式指定字号，refine 和 flow 会按行数重新分配段落空间，利用上下留白，保留段间距。检查到表格、分隔线等障碍时跳过自动分组。需要固定位置时可显式指定 size。也可给同页的多个正文编辑指定相同的非空字符串 group，按组统一可用字号。verify 从实际渲染文件的文字层检查组内字号是否一致。跨页、跨栏、未分组的正文仍需单独检查。

## 2. 翻译质量检查

```sh
python scripts/flow.py draft work v03 --font regular.ttf --strict --no-han --rules references/ko-review.json
python scripts/review.py audit source.pdf candidate.pdf audit.json --no-han --rules references/ko-review.json
```

两行分别示范分批生成和独立检查。flow 的 --strict 在成功构建后自动生成 audit.json。非严格样稿传入 --no-han 或 --rules 也会生成报告。查看 findings 和 images_to_review，按页处置。独立 audit 加 --strict 在存在提示时返回失败并保留报告，适用于已确认的规则集。图像清单仅列出需复核的图像，不判定图中文字是否已翻译。

- --no-han 仅用于目标不应含汉字的任务。检查可提取文字、书签、文件名和文档属性。第 0 页代表文档级提示。数字按页比较，仍需核对符号、单位、表格行列。
- cell 表示文字贴边或越界。tight-leading 表示相邻长行基线间距小于字号的 1.35 倍，可通过 --leading 调整阈值。启发式检查可能误报或漏报，尤其在多栏、分段字形和表格线不完整时。
- 规则文件采用 UTF-8 JSON。terms 按源文、目标文同页匹配，允许多个候选。avoid 标记待审表达，不自动替换。repeat 检查同一行相邻重复词。跨页或同页混用时需结合上下文核实。

```json
{"terms":{"网口":"LAN 포트","光模块":["광 모듈","SFP+ 모듈"]},"avoid":{"입력 소스 입력 있음":"영상 신호 있음"}}
```

韩文参考规则仅在适用时加载。先合并用户词表，保留型号、软件 UI 原有名称和指定表达。例如视频源字段名沿用 입력 소스，指示灯状态可用 영상 신호 있음 / 없음。指示灯闪烁可用 점멸，画面频闪另行处理。时间单位遵照用户规定。公司全称和版权主体优先使用经确认的正式名称，不能确认时保留原名并说明，避免自行推断公司法律形式。

## 3. 重绘图片标签

对原生文字验收后的候选稿运行 audit。用报告中的 sha256、xref、图片原始尺寸和所有出现页建立 labels.json。坐标是内嵌图片的原始像素，左上为原点，与页面截图不同。先检查图像和坐标，避开产品、引线、边框、二维码、标志和复杂背景。仅在用户允许修改相应文字时操作。

```json
{
  "sha256":"COPY_FROM_AUDIT",
  "images":[{"xref":12,"pages":[2,5],"labels":[
    {"box":[20,40,230,90],"text":"작동 표시등","size":24,"align":"center","fill":16777215,"color":0}
  ]}]
}
```

```sh
python scripts/redraw.py candidate.pdf labels.json localized.pdf --font regular.ttf --bold bold.ttf
python scripts/review.py diff candidate.pdf localized.pdf labels-diff.json --previews changes
python scripts/review.py audit source.pdf localized.pdf final-audit.json --no-han --rules references/ko-review.json
```

- 每个 xref 只写一次，pages 必须列全所有使用位置，同页重复出现也要重复页码。只想修改其中一处时先单独处理资源引用。重建后必须重新确认摘要和 xref。
- box 为整数像素 [左,上,右,下]，包含旧文字要清理的整片区域。fill 和 color 是十进制 RGB，白色为 16777215，黑色为 0。透明背景用 null 作为 fill，要求原图有软蒙版。支持 bold、min_size、leading、align 和 wrap。字号单位为图像像素。
- 适用于 8 位 RGB、兼容 ICC 及相应灰度软蒙版。仅支持无底色预混或黑色预混蒙版。复杂色彩空间、非均匀背景、扫描件全文和矢量轮廓字应另行处理。工具不做 OCR。重绘文字为像素，需视觉检查，无法搜索复制。
- 图片专门改动会使无正文编辑页的渲染变化。此时保留重绘前成功的 layout.py verify 记录，另用重绘工具的文字、未涉及页面和属性检查，再逐个检查 diff 的区域。在可直接验证的文件上仍运行最终 verify。

## 4. 版本差异

```sh
python scripts/review.py diff previous.pdf revised.pdf delta.json --dpi 144 --previews changed-pages
```

按相同 DPI 比较渲染像素。changes 中的 size_px 和 tiles_px 表示整页宽高和变化的 48 像素网格边界，可交给 flow.py crop。可选 --previews 只写出有变化页的前后整页图。首次验收逐页看，迭代时复用已确认且渲染一致的页面记录。未看过的页面仍需检查。微小差异可提高 DPI。像素相同无法证明书签、文本层、链接和元数据相同。
