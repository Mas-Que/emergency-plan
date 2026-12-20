# emergency-plan

用于拆解中文应急预案的 Codex Skill。支持扫描 PDF、图文混合 PDF、文字 PDF、OFD 和 DOCX，可提取响应分级、组织职责、报告时限，生成有出处的只读流程预览。

## 安装

当前固定版为 [v1.5.0](https://github.com/Mas-Que/emergency-plan/releases/tag/v1.5.0)。下载该版本的 `emergency-plan-1.5.0.zip`，将其中的 `emergency-plan` 目录放入 `~/.codex/skills/`，或用以下命令安装。重开 Codex 会话后使用。

```sh
git clone --depth 1 --branch v1.5.0 https://github.com/Mas-Que/emergency-plan.git ~/.codex/skills/emergency-plan
```

在 Codex 中输入「使用 $emergency-plan 拆解我提供的预案，列出各级启动依据、处置步骤和待核事项」。

## 扫描 PDF

在 Codex 中输入「用 $emergency-plan 拆解这份扫描 PDF，按物理页列出识别结果、未读页和需要复核的数字」。也可在 Skill 目录运行以下命令。

```sh
python3 -B scripts/frontend_view.py 预案.pdf --output 自动稿.json
python3 -B scripts/frontend_view.py 预案.pdf --ocr 2,5-7 --output 指定页重扫.json
```

所有 PDF 均需本机 Poppler（`pdfinfo`、`pdftotext`、`pdfimages`）。OCR 还需 `pdftoppm`。macOS 优先用 Swift 命令行工具编译随附的 Apple Vision 识别程序。其他平台或没有可用编译器时使用本地 Tesseract，需 `chi_sim` 简体中文语言包，可选 `eng`。请确认运行环境允许本地编译及调用识别引擎。脚本不联网，临时页图用完即删。自动稿包含识别出的原文，请按原件的保密要求保管。

| 参数 | 识别范围 |
|---|---|
| `--ocr auto`（默认） | 逐页检查文字层，对无正文、仅有页码、大图配短标题或出现多处替换字符的页面尝试 OCR |
| `--ocr 2,5-7` | 仅重读指定物理页，其余页使用文字层。适合正文中嵌有图片表格、自动模式漏读的情况 |
| `--ocr all` | 重读全本，适合文字层严重错乱的文件 |
| `--ocr off` | 仅使用文字层 |

重扫成功的页只使用一份识别文字，失败时保留原文字层并记录原因。单次最多 300 页。按需识别可能漏掉已有较多文字的页面中的图片，发现缺段时指定页码重扫。逐页结果见 `pdfScan.pages`，`ocr` 为候选文字，`unreadable` 为未读到正文，`failed` 为识别失败。未尝试识别时无 `pdfScan`。全本读不到正文时会报错。

逐页对照原图复核文号、等级、决定主体、比较符、时限和跨页表格。遇到扫描页或未读页，全稿节点均标为待核，以防跨页继承错误。OCR 仅用于只读自动稿。严格导出和审阅包引文核验使用原件文字层，纯扫描件须先人工核对并取得可核验的文字版，重新登记版本和指纹。

## 本地验证

使用 Python 3.10+。OFD、DOCX 可离线解析。在仓库根目录运行以下命令。

```sh
python3 -B -m unittest discover -s scripts
python3 -B scripts/screen_workflow.py assets/demo.json --level 1
python3 -B scripts/frontend_view.py 预案.docx --output 初稿.json
```

公开版仅附模拟流程，编号、引文和摘要均为演示占位。未附真实预案、项目业务配置、后台或大屏。大屏适配检查为可选项，需另行提供目标系统的 JavaScript 模块。批量回归需自备清单和原件，详见 [回归指南](references/公开预案与回归.md)。

自动提取结果需要业务复核，尤其要区分本级启动与上下级配合。请勿将结果直接用于启动响应或实际调度。提交问题时请使用脱敏样例。

## 许可

Copyright (C) 2026 Mas-Que

本项目按 [GNU GPL 第 3 版](LICENSE)（GPL-3.0-only）发布，不提供任何担保。
