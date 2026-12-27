# emergency-plan

把中文应急预案整理成有原文出处的响应流程和人工核对表，用于查清哪些条款适用于本级、由谁建议或批准、各单位何时做什么。可处理 OFD、DOCX、文字 PDF、扫描或图文混合 PDF，也可离线初筛已保存的政府网页。

v1.6.0 支持国家、省、市州、县区、乡镇街道、村社和单位等层级，提供 52 组专题核对提示，涵盖自然灾害、城市运行、交通运输、生产安全和民生保障等。专题提示用于提醒查漏，具体条件和职责取自原件。

## 安装

当前固定版为 [v1.6.0](https://github.com/Mas-Que/emergency-plan/releases/tag/v1.6.0)。下载 [emergency-plan-1.6.0.zip](https://github.com/Mas-Que/emergency-plan/releases/download/v1.6.0/emergency-plan-1.6.0.zip)，将其中的 `emergency-plan` 目录放入 `~/.codex/skills/`，或用以下命令安装。重开 Codex 会话后使用。

```sh
git clone --depth 1 --branch v1.6.0 https://github.com/Mas-Que/emergency-plan.git ~/.codex/skills/emergency-plan
```

从 ZIP 升级时，先将旧版移到技能目录之外备份，再放入新的 `emergency-plan` 文件夹。保留 `assets/city_codes.json`，缺少它会影响县级市识别。

在 Codex 中输入「使用 $emergency-plan 拆解这份预案，分列本级启动、上下级联动与终止职责，附条款出处和待核问题」。

## 生成核对表

如需直接运行脚本，在 Skill 目录执行以下命令，文件名替换为自己的原件。使用 Python 3.10 或更高版本，PDF 依赖见下节。

```sh
python3 -B scripts/frontend_view.py 预案.docx --output 自动稿.json --review-markdown 核对表.md
```

先读核对表，再按页码、段落和原文回查自动稿。以街道防汛预案为例，市级发布预警、街道决定响应、村社接令转移应分别登记。只列预警颜色或响应级数时，保留待核项，不补写启动级别。

| 自动稿字段 | 要核对的内容 |
|---|---|
| `planProfile` | 主体、层级依据、专题。离线市名表采用民政部 2023 年行政区划代码，需按预案生效时间复核 |
| `responseReview` | 本级与其他层级的分级、建议、报批、签发、决定和实施。候选为空不代表没有相应职责 |
| `indicatorReview` | 原文数值、上下限、是否包含端点、时间窗口及组合条件 |
| `actionReview.actions` | 报送、会商、启动、处置、终止、恢复等动作，逐项检查主体、起点和时限 |

自动稿标记 `skillVersion=1.6.0`，原件解析标记 `ruleVersion=1.5.1`。复核线索不改变正式等级、判据、调度权限或主流程。只有不带审阅包的自动初筛可使用 `--review-markdown`。原件和输出可能含个人或业务信息，请限定访问范围。

从 v1.5.0 升级时，如果你的程序读取 `responseReview.clues`，请一并检查 `signals`。新版将无法归属、预警、终止和待核信息单列，`kind` 也细分为启动、报批、签发和实施等类别。遇到未识别类别，保留原文供人工核对。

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

OFD、DOCX 可用 Python 标准库离线解析。在仓库根目录运行以下命令。

```sh
python3 -B -m unittest discover -s scripts
python3 -B scripts/screen_workflow.py assets/demo.json --level 1
python3 -B scripts/frontend_view.py 预案.docx --output 初稿.json
```

公开版附模拟流程和带来源的市名代码表。模拟流程的编号、引文和摘要均为演示占位。未附真实预案、项目业务配置、后台或大屏。大屏适配检查为可选项，需另行提供目标系统的 JavaScript 模块。批量回归需自备清单和原件，详见 [回归指南](references/公开预案与回归.md)。

自动提取结果需要业务复核，尤其要区分本级启动与上下级配合。请勿将结果直接用于启动响应或实际调度。提交问题时请使用脱敏样例。

## 许可

Copyright (C) 2026 Mas-Que

本项目按 [GNU GPL 第 3 版](LICENSE)（GPL-3.0-only）发布，不提供任何担保。
