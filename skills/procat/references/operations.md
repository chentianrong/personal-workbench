# 编辑记录

先选定已就绪工作台。将 `WORKSPACE_ID` 替换为 [发现结果](connection.md) 的 ID。

## 创建

```text
procat --workspace "WORKSPACE_ID" create RESOURCE --json "@payload.json"
```

`RESOURCE` 取下列资源名。把字段写入 UTF-8 的 `payload.json`，然后回读返回的 `id`。

- `projects`：必填 `name`，可选 `description`。
- `tasks` 必填 `title`、`status`、`priority`。可选 `description`、`project_id`、`due_date`。
- `notes`：必填 `title`，可选 `body`、`project_id`、`tag_ids`。
- `bookmarks`：必填 `title` 和 `url`，可选 `body`、`project_id`、`tag_ids`。
- `tags`：必填 `name`。

「写个笔记：今天天气不错，调研 Transformer」可用以下内容，标题从意图提炼，正文保留原话。

```json
{"title":"调研 Transformer","body":"今天天气不错，调研 Transformer"}
```

### 新建任务

核对用户是否已明确给出状态、优先级和截止日期。用户说「无截止日期」即已给出截止日期。三项都明确且任务目标明确时，可直接创建。

1. 有缺项时，只追问缺失项，并说明这些项的默认值。状态默认为未开始（`todo`），优先级默认为低（`low`），截止日期默认为无（`null`）。
2. 用户回复后，保留已给出的值，给仍缺失的项填入默认值。列出最终状态、优先级和截止日期，并请用户确认。即使用户补齐三项或回复「按默认」，也要先给出这次汇总。用户在确认时修改任一项，使用更新后的值重新汇总并等待确认。
3. 收到对最终值的确认后才执行创建。始终显式提交三项，回读核对标题、项目及三项字段。没有项目时省略 `project_id`，任务进入收件箱。

「新建任务项，明天爬山」只需先追问状态和优先级。从工作台就绪结果读取 `today`，按日历加一天写入 `due_date`。状态用 `todo`、`in_progress`、`done`，优先级用 `none`、`low`、`medium`、`high`。明确无截止日期时，提交示例如下。

```json
{"title":"核对目录","status":"todo","priority":"low","due_date":null}
```

## 修改或删除

```text
procat --workspace "WORKSPACE_ID" get RESOURCE "RECORD_ID"
procat --workspace "WORKSPACE_ID" update RESOURCE "RECORD_ID" --revision REV --json "@changes.json"
procat --workspace "WORKSPACE_ID" delete RESOURCE "RECORD_ID" --revision REV
```

先按 [查询记录](api.md) 找到目标，从 `get` 取 `id` 和 `revision`。更新文件只写要改的字段。删除同名笔记时，先用项目名称或更新时间让用户选定，再刷新修订号。删除笔记或书签会一并删除其附件。删除标签会移除相应关联。仍包含记录的项目可能无法直接删除，可按用户意图归档。

`update` 返回更新后的记录，`delete` 返回 `deleted` 中的 ID。遇到错误按 [错误与回查](rest.md) 处理。

## 归档、恢复项目

```text
procat --workspace "WORKSPACE_ID" archive "PROJECT_ID" --revision REV
procat --workspace "WORKSPACE_ID" restore-project "PROJECT_ID" --revision REV
```

用 `get projects` 取得当前修订号。查询已归档项目时传入 `{"include_archived":true}`。归档将项目和所属记录移出默认活跃视图，恢复后回到活跃视图。核对返回的 `archived_at`。

## 批量更新任务

```text
procat --workspace "WORKSPACE_ID" batch-update --query "@query.json" --where "@where.json" --json "@changes.json"
```

- `query.json` 定义列表范围，例如项目 ID 和 `priority`。
- `where.json` 定义额外匹配条件，例如 `{"status":["todo","in_progress"]}`。
- `changes.json` 只列要改的任务字段。先用 `list tasks` 查清用户指的范围。
- 每条记录独立更新。报告 `updated`、`skipped`、`failed` 的数量和需要处理的失败。退出码 2 表示至少一条失败，已成功的记录仍然有效。

## 设置时区

```text
procat workspace status --workspace "WORKSPACE_ID" --json
procat --workspace "WORKSPACE_ID" timezone "Asia/Shanghai" --revision REV
```

`REV` 取自第一条的设置 `revision`。用用户所指的 IANA 时区替换示例值。核对返回的 `timezone` 和 `today`。时区会影响今天、逾期视图及完成日期统计。
