# 查询记录

用实际脚本路径替换 `SCRIPT`，用 `status` 返回的地址和目录替换 `URL`、`DATA_DIR`。

`RESOURCE` 是 `projects`、`tasks`、`notes`、`bookmarks` 或 `tags`。`--query "@文件名.json"` 读取 UTF-8 JSON 对象。相对路径从当前工作目录解析，也可使用绝对路径。

## 已有记录 ID

```text
python "SCRIPT" --url "URL" --data-dir "DATA_DIR" get RESOURCE "ID"
```

用记录的 UUID 替换 `ID`。从结果读取详情和 `revision`。要更新或删除时，使用这次返回的修订号。

## 已有确切名称或标题

示例查找「官网改版」项目中的「核对目录」任务。

1. 查项目。

   ```text
   python "SCRIPT" --url "URL" --data-dir "DATA_DIR" resolve projects "官网改版"
   ```

2. 项目的 `match` 为 `unique` 时，把 `items[0].id` 写入 `scope.json` 的 `project_id`。

   ```json
   {"project_id":"PROJECT_ID"}
   ```

3. 在该项目内查标题。

   ```text
   python "SCRIPT" --url "URL" --data-dir "DATA_DIR" resolve tasks "核对目录" --query "@scope.json"
   ```

4. 根据 `match` 继续。

   - `unique`。使用唯一候选的 `id` 和 `revision`。
   - `ambiguous`。用已知的项目或状态继续缩小范围。仍有多个候选时，列出差异供用户选定。
   - `not_found`。核对筛选范围。只有部分名称时，改用 `search`。

项目和标签按 `name` 匹配，其他资源按 `title` 匹配。确切名称查找区分原文。

## 查看列表

示例查询逾期任务。先将下面的对象写入 `scope.json`。

```json
{"view":"overdue"}
```

```text
python "SCRIPT" --url "URL" --data-dir "DATA_DIR" list tasks --query "@scope.json"
```

默认遍历全部页面并输出数组。只要某一页时，在 `scope.json` 写入 `{"offset":50,"limit":50}`，并使用下列命令。返回 `items`、`total`、`next_offset`。

```text
python "SCRIPT" --url "URL" --data-dir "DATA_DIR" list tasks --page --query "@scope.json"
```

### 筛选字段

- `projects`。`archived:true` 只看归档项目，`include_archived:true` 包含归档项目。
- `tasks`。`project_id`、`status`、`priority`、`due_from`、`due_to`、`include_archived`、`view`。日期用 `YYYY-MM-DD`，包含范围两端。
- `notes` 和 `bookmarks`。`project_id`、`tag_id`、`unassigned`、`include_archived`。`unassigned:true` 仅返回没有项目的条目。
- `tags`。可指定页大小和排序。按标签名查找用 `resolve tags "标签名"`。

`view` 取 `all`、`inbox`、`today` 或 `overdue`。`inbox` 是无项目任务。`today` 和 `overdue` 返回活跃范围内尚未完成的对应任务。

每页 `limit` 为 1–200，默认 50。默认按 `updated_at` 降序。`direction` 可为 `asc` 或 `desc`。所有资源可按 `created_at` 和 `updated_at` 排序，项目和标签还支持 `name`，任务支持 `title`、`due_date` 和 `status`，笔记和书签支持 `title`。到期视图使用服务提供的期限和优先级顺序。

## 只有关键词

```text
python "SCRIPT" --url "URL" --data-dir "DATA_DIR" search "关键词" --query "@search.json"
```

可省略 `--query`。`search.json` 支持 `kind`、`project_id`、`tag_id`、`include_archived` 和 `limit`。

```json
{"kind":"task","include_archived":true}
```

- `kind` 为 `project`、`task`、`note` 或 `bookmark`。想找标签时用 `resolve tags`。
- 需要搜索已完成任务或已归档内容时，传 `include_archived:true`。
- 从结果取 `kind` 和 `id`。将 `kind` 换成对应复数资源名，使用本页的 `get` 命令读取详情。
