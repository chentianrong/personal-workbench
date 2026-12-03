# REST API 对照

Skill 通过 `scripts/procat.py` 执行下列请求。地址是本机 ProCat 服务，路由统一以 `/api/v1` 开头。

## 服务和请求头

- `status` 读取 `GET /health`、`GET /settings` 和 `GET /openapi.json`。`/docs` 可查看服务提供的 API 文档。
- 所有写入请求带 `X-Workbench-Request: 1`。JSON 请求带 `Content-Type: application/json`。
- 版本化写入用 `If-Match` 发送刚读取的 `ETag`，例如 `"3"`，包含引号。
- 上传与 ZIP 恢复用 `multipart/form-data`，文件字段为 `file`。

## 记录和设置

- `list`、`resolve` 为 `GET /{resource}`。`resolve` 在收到列表后精确匹配。
- `get` 为 `GET /{resource}/{id}`。
- `create` 为 `POST /{resource}`，成功码为 `201`。
- `update` 为 `PATCH /{resource}/{id}`。
- `delete` 为 `DELETE /{resource}/{id}`，成功码为 `204`。
- `archive` 为 `POST /projects/{id}/archive`。`restore-project` 为 `POST /projects/{id}/restore`。
- `search` 为 `GET /search?q=KEYWORD`。`timezone` 为 `PATCH /settings`，正文为 `{"timezone":"IANA_NAME"}`。

## 文件和批处理

- `attachments` 和 `upload` 分别为 `GET` 和 `POST /{notes或bookmarks}/{id}/attachments`。
- `attachment` 和 `delete-attachment` 分别为 `GET` 和 `DELETE /attachments/{id}`。
- `download` 为 `GET /attachments/{id}/content`。`backup` 为 `POST /backups`。两者返回二进制内容。
- `restore-workspace` 为 `POST /restores`，成功码为 `201`，返回新工作台 `data_dir`。
- `batch-update` 先遍历 `GET /tasks`，再逐条读写。`weekly` 读取任务列表，带 `--save` 时另发 `POST /notes`。
