# 错误与回查

`procat` 的业务输出为 JSON。成功结果在标准输出。失败时从标准错误读取 `error.code`、`message` 和可选的 `details`。

## 定位与连接

- `workspace_required` → 选定工作台后，将 `--workspace "WORKSPACE_ID"` 放在业务子命令前。
- `workspace_not_found`、`workspace_ambiguous` → 重新运行 `workspace list --json`，按显示名称和来源确认。
- `workspace_not_ready`、`service_unavailable` → 查目标状态，必要时启动并等待 `ready`。
- `workspace_mismatch` → 重新发现和核对目标。确认前停止针对该地址的操作。

## 写入结果

- 创建任务请求必填 `title`、`status`、`priority`。`due_date` 接受日历日期或 `null`。自然语言任务创建按 [新建任务](operations.md#新建任务) 执行。
- `revision_conflict` → 用 `get` 重读目标。检查原意图依据的字段是否变化，再用新的修订号决定是否继续。
- `result_unknown` → 先查原操作可能产生的记录。新增用标题和正文找候选，修改用 ID 重读，删除查原 ID，文件操作查附件或恢复列表。核对后再决定是否重试。
- `validation_error`、`invalid_input` → 查当前子命令的 `--help`，对照字段类型和错误详情修正。
- `storage_busy` → 查当前状态，等待现有操作完成。重试前先确认上一条写入的结果。
- 批量操作退出码为 2 时，解析标准输出的 `failed`、`updated` 和 `skipped`，逐项处理失败。
