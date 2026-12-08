---
name: procat
description: 用自然语言安装、打开和管理本机 ProCat 个人工作台。处理查看工作台、记录笔记、管理任务、项目、书签、标签、附件、搜索、备份恢复和周回顾。用户提到工作台，或在 ProCat 上下文中要求记笔记、创建任务或查询记录时使用。
compatibility: ProCat Python SDK 1.1.0，Python 3.11 或以上。通过终端运行 SDK 安装的 procat。
metadata:
  version: "1.1.0"
---

# ProCat

## 定位工作台

1. 运行 `procat --version`。找不到命令时，根据 [安装与启动](references/connection.md) 检查已有安装。
2. 运行 `procat workspace list --json`。结合用户说的名称、上次选定的工作台、`items[].name` 和 `source` 选出目标。默认个人工作台和恢复副本有各自的 ID。出现多项且无法定位时，用工作台名称、来源或恢复时间请用户选择。
3. 用选定项的 `id` 替换 `WORKSPACE_ID`。先查状态，必要时启动。等到 `status: "ready"` 后继续原请求。

```text
procat workspace status --workspace "WORKSPACE_ID" --json
procat workspace start --workspace "WORKSPACE_ID" --json
```

`ready` 表示可执行操作。 `stopped` 或 `starting` 时可运行 `start`。 `failed` 时核对 `error.code`，按 [安装与启动](references/connection.md) 处理。只有一项也要核对来源和用户所指目标。

## 按请求选择操作

- 安装、打开或退出工作台 → [安装与启动](references/connection.md)。
- 看工作台、找记录、列项目、检查今天和逾期 → [查询记录](references/api.md)。
- 记笔记、建任务、编辑、删除、归档、调整时区 → [编辑记录](references/operations.md)。
- 上传、下载、删除附件 → [附件](references/attachments.md)。
- 导出 ZIP 或恢复旧工作台 → [备份与恢复](references/backup.md)。
- 查看或保存本周总结 → [周回顾](references/weekly.md)。

## 执行与反馈

- 业务命令统一以 `procat --workspace "WORKSPACE_ID"` 开头。记录 ID 和修订号取自命令输出，用户通常只需描述要操作的内容。
- 更新或删除前读取目标。多个同名记录用项目、更新时间或内容摘要消歧。目标明确且用户已授权时执行并核对结果。
- 带多行正文或中文的写入可用 UTF-8 JSON 文件。将命令中的 `"@payload.json"` 替换为实际文件路径，保留前导 `@`。
- 写入结果不确定、版本冲突或身份变化时，按 [错误与回查](references/rest.md) 核对后续动作。用普通语言反馈实际完成的操作和必要的下一步。
