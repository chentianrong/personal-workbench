# 备份与恢复

## 导出

```text
procat --workspace "WORKSPACE_ID" backup "DESTINATION_ZIP"
```

从发现结果选定源工作台。使用父目录已存在的新文件路径。备份 ZIP 包含记录、设置和附件，按用户授权的范围保存和分享。读取结果的 `path`，确认文件存在并报告位置。

## 恢复成独立工作台

```text
procat --workspace "WORKSPACE_ID" restore-workspace "SOURCE_ZIP"
procat workspace start --workspace "RESTORED_ID" --json
procat workspace status --workspace "RESTORED_ID" --json
```

第一条的工作台是已就绪的恢复入口。源 ZIP 取用户选定的本地文件。恢复会创建独立副本，结果中的 `id` 就是 `RESTORED_ID`。用户要求打开副本时执行第二、三条，再用副本 ID 查询目标记录。启动端口由 SDK 分配。

遇到损坏或不受支持的 ZIP 时，汇报错误并核对源文件。遇到 `result_unknown` 时先检查 `error.details.candidate_directories` 和 `workspace list`，避免重复创建副本。
