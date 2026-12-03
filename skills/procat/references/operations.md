# 修改记录

用实际脚本路径替换 `SCRIPT`，用 `status` 返回值替换 `URL`、`DATA_DIR`。把示例的 JSON 对象写入指定的 UTF-8 文件。

## 新建记录

1. 按资源准备 `new.json`。例如将「核对目录」添加到任务收件箱。

   ```json
   {"title":"核对目录","priority":"high"}
   ```

2. 执行命令。`RESOURCE` 用 `projects`、`tasks`、`notes`、`bookmarks` 或 `tags`。

   ```text
   python "SCRIPT" --url "URL" --data-dir "DATA_DIR" create RESOURCE --json "@new.json"
   ```

3. 用返回的 `id` 和名称或标题确认已创建，新任务还应核对项目和期限。

### 字段

- `projects`。必填 `name`，可填 `description`。
- `tasks`。必填 `title`，可填 `description`、`project_id`、`due_date`、`status`、`priority`。
- `notes`。必填 `title`，可填 `body`、`project_id`、`tag_ids`。
- `bookmarks`。必填 `title` 和 HTTP(S) `url`，可填 `body`、`project_id`、`tag_ids`。
- `tags`。必填 `name`。

任务状态为 `todo`、`in_progress`、`done`，优先级为 `none`、`low`、`medium`、`high`。期限使用 `YYYY-MM-DD`。省略 `project_id` 可创建收件箱任务。

## 更新或删除一条记录

1. 用 `get` 读取目标，把 `id` 和 `revision` 分别填入 `ID` 和 `REV`。

   ```text
   python "SCRIPT" --url "URL" --data-dir "DATA_DIR" get RESOURCE "ID"
   ```

2. 更新时在 `patch.json` 写入要改的字段。下例完成一条任务，`RESOURCE` 用 `tasks`。

   ```json
   {"status":"done"}
   ```

   ```text
   python "SCRIPT" --url "URL" --data-dir "DATA_DIR" update RESOURCE "ID" --revision REV --json "@patch.json"
   ```

3. 用户要求删除时，执行下面的命令。成功返回 `deleted`。

   ```text
   python "SCRIPT" --url "URL" --data-dir "DATA_DIR" delete RESOURCE "ID" --revision REV
   ```

更新后查看返回的字段和修订号。任务期限或项目关联可设 `null` 清除。`tag_ids` 是完整数组，更新标签前先读取现有列表，`[]` 会清空标签。删除笔记或书签会删除其附件。删除项目会解除旗下记录的项目关联。

## 批量改期

下面以「把某项目未完成的高优先级任务改到周五」为例。

1. 查到项目的唯一 ID，写入 `scope.json`。查询字段与任务列表相同。

   ```json
   {"project_id":"PROJECT_ID","priority":"high"}
   ```

2. 将未完成状态写入 `where.json`。键按等值匹配，数组表示符合其中任一值。单凭任务列表筛选就能限定目标时，可省略 `--where`。

   ```json
   {"status":["todo","in_progress"]}
   ```

3. 根据 `status.today` 计算周五，写入 `patch.json`。

   ```json
   {"due_date":"2026-12-04"}
   ```

4. 执行批量更新。`--query` 和 `--json` 是必填项。脚本读取所有匹配页，再逐条复核和修改。

   ```text
   python "SCRIPT" --url "URL" --data-dir "DATA_DIR" batch-update --query "@scope.json" --where "@where.json" --json "@patch.json"
   ```

5. 报告 `updated`、`skipped`、`failed`。退出码 `2` 且输出中有 `failed` 表示批次部分失败，已成功的修改生效。针对异常项回查。

## 归档、取消归档或调整时区

用 `get projects PROJECT_ID` 获取项目 ID 和 `revision`。根据用户请求选择下面一条命令，核对 `archived_at`。

```text
python "SCRIPT" --url "URL" --data-dir "DATA_DIR" archive "PROJECT_ID" --revision REV
python "SCRIPT" --url "URL" --data-dir "DATA_DIR" restore-project "PROJECT_ID" --revision REV
```

调整时区时，使用 `status.revision`，并将 `Asia/Shanghai` 替换为用户要设置的 IANA 时区。返回中核对 `timezone` 和 `today`。

```text
python "SCRIPT" --url "URL" --data-dir "DATA_DIR" timezone Asia/Shanghai --revision REV
```

## 写入异常

- `revision_conflict`。先读 `error.details.current`。缺少当前记录时，用 `get` 或 `status` 回查。目标字段已被改动时，报告差异并保留当前值。脚本仅在重新读取确认目标字段和范围仍符合时自动重试。
- `result_unknown`。先检查 `error.details`。更新或删除按 ID 回查，创建和上传查 `recheck`，恢复查 `candidate_directories`。确认上一请求未成功后再重试。
- `project_archived`。报告涉及的项目。用户要求取消归档后，用 `restore-project`，再重新定位记录。
- `storage_busy`。先重读目标，确认原操作仍适用再重试。
- 命令错误从 stderr 的 `error.code`、`error.message` 和可选 `error.details` 读取。参数格式有疑问时运行对应子命令的 `--help`。
