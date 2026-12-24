# 文字替换清单

使用 Python 3.11 或更高版本。安装依赖后，从技能目录运行以下命令。案例中 `work` 是独立的工作目录。路径含空格时用引号。对同一份源文件使用同一版 PyMuPDF 完成提取和生成。

```sh
python scripts/layout.py inspect source.pdf work/layout.json
python scripts/layout.py render source.pdf work/before --dpi 144
python scripts/layout.py build source.pdf work/plan.json work/out.pdf --font regular.ttf --bold bold.ttf
python scripts/layout.py verify source.pdf work/plan.json work/out.pdf
python scripts/layout.py render work/out.pdf work/after --dpi 144
```

输出路径须为新文件。迭代时用新的工作子目录或不同文件名。工具不会把 PDF 发给翻译 API。Agent 负责创建 UTF-8 编码的 plan.json。

## 从 layout.json 到 plan.json

inspect 输出文件摘要、页码、旋转角、页面大小、图片数量和非空行。行 ID 取决于解析器的提取顺序。先核对坐标再编辑。下面结构示例中的哈希、行号和坐标都要按实际输入替换。

```json
{
  "sha256": "COPY_FROM_LAYOUT_JSON",
  "edits": {
    "p1-2": {
      "text": "광 컨버터", "box": [65, 200, 320, 232],
      "size": 22, "min_size": 19, "bold": true
    },
    "p1-3": {"text": "규격서", "bold": true, "align": "right"},
    "p2-7": {"text": "첫 번째 줄\n두 번째 줄", "box": [70, 120, 350, 160]},
    "p2-8": {"text": ""}
  },
  "metadata": {"title": "제품 규격서", "subject": "한국어 번역본"},
  "bookmarks": [[1, "제품 소개", 2]]
}
```

- `edits` 以提取的原行 ID 为键。省略一行会保留它。空文本会删除整行。合并相邻行时，在第一行写完整译文并扩大目标框，再将其余被合并行设为空。按段落的自然停顿手动插入换行。不会自动跨页。
- `box` 仅改变目标位置。单位为 PDF 点（1/72 英寸），原点为未旋转页面左上角，顺序为左、上、右、下。默认沿用源行边框。请先排除表格线、图片和邻近内容。工具只检测文字框之间的明显重叠。
- `size` 默认取主文字片段字号，按字体宽度及行高等比缩小。默认下限为原设置字号的 80%，可用 `--min-scale` 或单行 `min_size` 覆盖。对齐可选 left、center、right。默认水平居左、垂直居中。
- `color` 是十进制 RGB 整数。黑色为 0，白色为 16777215。`bold` 从原文字体标记推断，可手动指定。省略粗体文件时使用常规字体。使用允许嵌入、覆盖所有目标字符的静态 TrueType 字体。不要猜测字体授权。输入含复杂字形塑形或双向文字时用专用排版工具。
- 省略 `metadata` 会保留原文档属性。传入该对象将清空原文档信息与文档级 XMP，只写指定的 title、author、subject、keywords。不要为完成翻译擅自更改署名。只更新元数据可传空 edits，仍需提供字体参数。此操作不清理所有嵌入对象。
- 省略 `bookmarks` 保留原书签。设置后会替换为简单的 [层级, 标题, 页码] 清单，页码从 1 开始。有外部链接、精细定位或特殊动作的目录需另行处理。
- 若某页没有可编辑文字，可继续处理其他页，但必须对该页另行转写或明确标明未翻译。不能直接在原文上方叠加新文字。

可用 `python tests/smoke.py demo` 生成可直接检查的源文件、清单、译文及前后预览。
