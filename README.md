# aba-emergency-plan

用于拆解中文应急预案的 Codex Skill。支持响应分级、组织职责、报告时限、原文定位与只读流程预览。

## 安装

将仓库根目录放到当前用户的 Codex skills 目录，打开新会话。

```sh
git clone https://github.com/Mas-Que/aba-emergency-plan.git ~/.codex/skills/aba-emergency-plan
```

在 Codex 中输入「使用 $aba-emergency-plan 拆解我提供的预案，列出各级启动依据、处置步骤和待核事项」。

## 本地验证

使用 Python 3.10+。文字版 PDF 需要 Poppler。OFD、DOCX 可离线解析。在仓库根目录运行以下命令。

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
