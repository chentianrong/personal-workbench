## Why

ProCat 已提供本机 HTTP API、Python SDK 和命令行。增加名为 `procat` 的全局技能，让 Agent 能从任意聊天按需查询和管理工作台，并按用户指令完成写入。

## What Changes

- 在仓库提供 `skills/procat/` 技能源文件，包含简体中文 `SKILL.md`、`scripts/`、`references/` 和 `assets/`。默认安装目录为 `~/.agents/skills/procat/`。
- 支持自然语言触发和 `$procat` 显式调用，覆盖项目、任务、笔记、书签、标签、附件、搜索、设置、备份和恢复。
- 明确指令直接执行。目标有歧义时先澄清。开放式整理先给出拟调整项，由用户决定是否执行。
- 提供工作台定位、分页、版本校验、部分失败处理和 ZIP 恢复的操作指引，并附中文周回顾模板。

## Capabilities

### New Capabilities

- `procat-agent-skill`：技能的交付与调用、工作台识别、按需执行、冲突处理和结果反馈。

### Modified Capabilities

## Impact

- 使用现有 `/api/v1`、`personal_workbench` 和 `personal-workbench` 接口。
- `add-api-command-scripts` 是单独的 OpenSpec 变更，目前只有脚手架。若实现时已交付兼容命令，则优先复用。当前变更可基于现有正式接口独立完成。
