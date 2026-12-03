# 周回顾

## 生成或保存

```text
procat --workspace "WORKSPACE_ID" weekly
procat --workspace "WORKSPACE_ID" weekly --week 2026-12-02
procat --workspace "WORKSPACE_ID" weekly --week 2026-12-02 --save
```

`WORKSPACE_ID` 取自选定工作台。省略 `--week` 时使用工作台当地本周。指定日期时用目标周内任一天，格式为 `YYYY-MM-DD`。周一到周日为一周。

- **进行中**列生成时状态为进行中的任务。
- **已逾期**列生成时已过截止日且尚未完成的任务。
- **本周完成**列目标周内完成的任务，完成日期按工作台时区统计。

用户要求查看时展示输出的 `body`。用户要求保存时加 `--save`，从 `note.id` 取新笔记 ID 并核对回读。示例见 [填好的周回顾](../assets/weekly-review.md)。
