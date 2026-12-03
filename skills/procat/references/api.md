# 查询记录

## 概览工作台

先按 [入口](../SKILL.md) 选定并启动目标。用目标的 `id` 替换下面的 `WORKSPACE_ID`。

```text
procat --workspace "WORKSPACE_ID" list projects
procat --workspace "WORKSPACE_ID" list tasks --query "@today.json"
procat --workspace "WORKSPACE_ID" list tasks --query "@overdue.json"
```

`today.json` 写入 `{"view":"today"}`，`overdue.json` 写入 `{"view":"overdue"}`。按请求概括项目、今日事项和逾期事项。

## 找一条记录

```text
procat --workspace "WORKSPACE_ID" resolve notes "调研 Transformer"
procat --workspace "WORKSPACE_ID" search "Transformer"
procat --workspace "WORKSPACE_ID" get notes "RECORD_ID"
```

- `resolve` 按项目或标签的 `name`、其他资源的 `title` 精确匹配。 `unique` 时取 `items[0].id`。 `ambiguous` 时按项目等信息缩小范围。 `not_found` 时可用关键词搜索。
- `search` 搜索项目、任务、笔记和书签。可以用 `--query "@search.json"` 传入 `kind`、`project_id`、`tag_id`、`include_archived` 或 `limit`。 `kind` 的值是 `project`、`task`、`note` 或 `bookmark`。
- `get` 的记录 ID 取自列表、搜索或精确查找。修改或删除前读取该记录的 `revision`。

## 列表、筛选和分页

```text
procat --workspace "WORKSPACE_ID" list tasks --query "@filters.json"
procat --workspace "WORKSPACE_ID" list tasks --page --query "@page.json"
```

`list` 和 `resolve` 可用 `projects`、`tasks`、`notes`、`bookmarks`、`tags`。省略 `--query` 时使用默认范围。

- 项目支持 `archived`、`include_archived`。
- 任务支持 `project_id`、`status`、`priority`、`due_from`、`due_to`、`include_archived` 和 `view`。 `view` 可取 `all`、`inbox`、`today` 或 `overdue`。收件箱是未分配项目的任务。
- 笔记和书签支持 `project_id`、`tag_id`、`unassigned`、`include_archived`。
- 从 `resolve projects` 或 `resolve tags` 读取筛选用的 ID。时间范围用 `YYYY-MM-DD`，包含两端。
- 列表默认翻页并返回数组。单页查询在 `page.json` 写入 `{"offset":50,"limit":50}`，输出 `items`、`total` 和 `next_offset`。每页 `limit` 支持 1–200。
- 列表支持 `sort` 和 `direction`。方向为 `asc` 或 `desc`。共用排序字段为 `created_at` 和 `updated_at`，项目和标签支持 `name`，任务支持 `title`、`due_date`、`status`，笔记和书签支持 `title`。
