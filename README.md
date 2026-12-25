# PDF Layout Translation

Translate technical PDFs with an agent while keeping original artwork, vector rules and searchable text. 用本地 Python 工具提取版面、替换指定文字、渲染预览并校验输出。适合技术规格书、设备手册和局部改字。

| 中文原件 · 自制样例 | 韩文译文 · 实际脚本输出 |
|---|---|
| ![Chinese sample page](assets/before.png) | ![Korean sample page](assets/after.png) |

[技能入口](SKILL.md) · [清单格式和命令](references/workflow.md) · [复杂页面与验收](references/quality.md)

## 分批工作流

为 Codewhale + DeepSeek Flash 等上下文或视觉能力受限的组合提供 [分批命令与示例](references/fast-path.md)。用 `scripts/flow.py` 去重、分批保存、生成首批样稿，恢复时用 next。表格识别提供可修订的文本框。probe 检查宿主能否看图，crop 支持 PDF 点和整页像素坐标。原有 layout.py 命令保持兼容。

运行 `python -X utf8 tests/flow_test.py` 可在临时目录测试原有流程及新增功能，无需模型密钥。自动校验后仍需人工或视觉模型检查成品。

## 版式与译文审校

[使用示例和 JSON 格式](references/review.md) 涵盖以下命令。

| 工具 | 用途 |
|---|---|
| review.py refine | 识别表格边界、修正文字框并设置多行间距 |
| review.py audit | 检查实际文字位置、行距、数字、词表、重复词、残留文字和待复核图像 |
| redraw.py | 在给定的原始像素范围内重绘嵌入图像的标签，支持共享图和软蒙版 |
| review.py diff | 比较版本，列出变化页和区域，按需生成前后预览 |

分批流程严格构建时自动生成 audit.json。另运行 `python -X utf8 tests/review_test.py` 测试排版审校和图片处理。通用工具与语种无关，韩文规则文件按需加载。

## 安装

在项目根目录运行以下命令。示例使用 Python 3.11+ 和独立虚拟环境。可将克隆位置改为宿主的用户级技能目录。

```sh
git clone https://github.com/anzhi0708/pdf-layout-translation.git .agents/skills/pdf-layout-translation
cd .agents/skills/pdf-layout-translation
python -m venv .venv
```

Windows PowerShell

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe tests/smoke.py demo
```

macOS / Linux

```sh
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python tests/smoke.py demo
```

打开 `demo/before` 和 `demo/after` 对照页面。样例使用合成数据及 PyMuPDF 内置的 CJK 字体，在本地生成源 PDF、布局 JSON、翻译计划和结果。再次运行请换一个空目录，或省略 demo 在临时目录自测。

## 给 Agent 的请求

在支持 Agent Skills 的宿主中重新打开项目。Codewhale 可用 `/skill pdf-layout-translation`，Goose CLI 可用 `/skills pdf-layout-translation`。也可以直接要求 Agent 阅读本仓库的 SKILL.md 并执行。若使用上面的虚拟环境，请告知 Agent 解释器路径。

> 用 pdf-layout-translation 将附件译为韩文。先翻译首批正文并生成样稿，随后逐批处理表格和图内文字，保留型号、参数、插图与矢量线条。将译文写入新文件，逐页检查渲染结果，列明任何未能处理的区域。

LED 显控文档可以搭配 [led-ko-translation](https://github.com/anzhi0708/led-ko-translation) 统一术语和导出偏好。两套技能可独立使用。

## 能力边界

- 翻译、语义断行和视觉复核由宿主 Agent 或人工执行。脚本只使用本地文件，不调用模型 API。使用云端模型前请自行确认文档处理权限。
- 适合原生水平文字。长段落需要规划目标区域和显式换行。图片中文字、扫描件、复杂排版和特殊字体需要额外处理。内置命令可在指定矩形重绘标签，不提供 OCR 或复杂背景修复。
- 工具默认阻止覆盖现有输出、变更数字、缺字、明显文字重叠或过度缩小。保存前自动检查，仍需复核表格单元格、图片标注和视觉层次。
- 使用自备且允许嵌入的字体。工具依赖 [PyMuPDF](https://github.com/pymupdf/PyMuPDF)，分发或集成时请核对其许可条件。
