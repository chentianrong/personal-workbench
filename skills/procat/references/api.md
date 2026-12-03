# ProCat 操作参考

## 连接工作台

下文 `脚本` 指 `SKILL.md` 旁 `scripts/procat.py` 的绝对路径。全局选项放在子命令前。

```text
python 脚本 status
python 脚本 --url http://127.0.0.1:8766 status
python 脚本 --data-dir 数据目录 status
python 脚本 --offline --data-dir 数据目录 status
```

默认探测 `http://127.0.0.1:8765`。在线时用 `/api/v1/health`、`/api/v1/settings` 和 `/api/v1/openapi.json` 识别服务，`/docs` 也可查接口。HTTP 需要标准库。离线需要安装 ProCat SDK，可使用已安装 ProCat 的 Python 运行相同命令。目录由显式参数、`PERSONAL_WORKBENCH_DATA_DIR` 或 ProCat 平台默认位置确定。离线只打开已有 `workbench.sqlite3` 的目录。

当 `status` 返回 `confirmation_required: true` 时，先请用户选定工作台。选定后在写入命令中显式传入相应参数。明确的 HTTP 地址与所报告的数据目录不匹配时，应先核对服务。

## 常用命令

使用 `python 脚本 [全局选项] 子命令 --help` 查看参数。下方的 `ID` 和占位路径需替换。结构化参数用 UTF-8 JSON 对象，或用 `@文件路径` 读取 UTF-8 JSON。复杂文字、引号和换行建议通过文件参数传递。

- `list tasks --query @查询.json` 取全部页面。加 `--page` 时返回当前页及 `next_offset`。项目、笔记、书签和标签分别使用 `projects`、`notes`、`bookmarks`、`tags`。
- `resolve tasks "核对目录" --query @范围.json` 按名称精确查询，返回匹配状态和带 ID 的候选。项目和标签匹配 `name`，其他资源匹配 `title`。
- `get tasks ID`、`create tasks --json @新任务.json`、`update tasks ID --revision 1 --json @修改.json`、`delete tasks ID --revision 1`。资源也可换为 `projects`、`notes`、`bookmarks` 或 `tags`。
- `archive ID --revision 1` 和 `restore-project ID --revision 2` 用于项目。完成任务用 `status: "done"`，重新打开用用户指定的活动状态 `todo` 或 `in_progress`。
- `batch-update --query @范围.json --where @筛选.json --json @修改.json`。集合参数沿用任务列表。额外筛选为任务字段等值条件，数组表示字段可匹配的多个值。批次先取完候选并逐条复核，结果包含 `updated`、`skipped`、`failed`。部分失败时退出码为 2。
- `search "关键词" --query @范围.json`。也可用 `kind` 等字段过滤。多个结果类型合并时，同一 UUID 以资源类型区分。
- `status` 读取设置，`timezone Asia/Shanghai --revision 1` 更新时区。日期用 `YYYY-MM-DD`，优先级用 `none`、`low`、`medium`、`high`。

任务列表支持 `project_id`、`status`、`priority`、`due_from`、`due_to` 和 `include_archived`。`view=inbox` 代表独立任务。`today` 和 `overdue` 只返回活跃范围内的未完成任务。笔记、书签关联标签用 `tag_ids`。更新该字段会替换整个列表。先读取现有标签，再计算新增或移除后的结果。

例如，将项目内所有未完成的高优先级任务改到指定日期，可在 `--query` 中给出 `project_id` 和 `priority`，在 `--where` 中给出 `{"status":["todo","in_progress"]}`，并在 `--json` 中给出 `{"due_date":"2026-12-04"}`。

## 附件、备份和恢复

- `attachments notes 笔记ID` 或 `attachments bookmarks 书签ID` 列出附件。
- `upload notes 笔记ID 文件路径` 上传文件。附件大小上限由服务决定，ProCat 0.1.0 为 100 MiB。
- `attachment 附件ID` 查看元数据，`download 附件ID 输出文件` 下载，`delete-attachment 附件ID` 删除。
- `backup 工作台.zip` 输出 ZIP。选择可写路径。下载和备份默认要求输出文件不存在。
- `restore-workspace 工作台.zip` 通过本机服务恢复。传入 `--into 恢复父目录` 时用 SDK 恢复到指定父目录。离线恢复需提供 `--into`，该操作可以在尚无工作台的机器上执行。
- 恢复输出含实际生成的目录和打开命令的参数列表 `launch_args`。按当前 Shell 语法引用带空格的目录。命令示例为 `personal-workbench serve --data-dir "恢复后的目录"`。

HTTP 使用 `POST /api/v1/backups` 下载 ZIP，用 `POST /api/v1/restores` 的 multipart `file` 上传 ZIP。SDK 用 `wb.backup(路径)` 和 `Workbench.restore(来源, into=父目录)`。CLI 也支持 `personal-workbench backup ZIP --data-dir 目录` 和 `personal-workbench restore ZIP --into 父目录`。新目录恢复完成后原实例仍可使用。

## 版本与错误

HTTP 写入发送 `X-Workbench-Request: 1`，版本化写入将 GET 返回的强 `ETag` 原样放进 `If-Match`。SDK 通过 `expected_revision` 传同一修订号。遇到版本冲突时重新读取目标。如果实际目标字段或原筛选条件发生变化，保留当前数据并报告。可以安全重试的冲突只重试一次。

`result_unknown` 表示写入发出后连接中断。先核对返回的候选或目标状态。创建、上传及恢复的回查结果可能同时包含其他客户端的写入，因此根据可确认的结果向用户汇报。

## 周回顾

`weekly` 按工作台时区生成本周回顾。`weekly --week 2026-12-02` 选择包含指定日期的一周。`weekly --save` 另存为笔记。运行环境可通过系统 IANA 时区库或 Python 的 `tzdata` 数据包解析完成时间。进行中和逾期取当前状态，本周完成按 `completed_at` 统计，包含归档项目的已完成任务。
