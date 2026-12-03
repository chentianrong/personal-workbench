# 附件

先按 [查询记录](api.md) 找到笔记或书签，取记录 ID。将 `RESOURCE` 替换为 `notes` 或 `bookmarks`。使用已就绪的工作台 ID。

```text
procat --workspace "WORKSPACE_ID" attachments RESOURCE "RECORD_ID"
procat --workspace "WORKSPACE_ID" upload RESOURCE "RECORD_ID" "SOURCE_FILE"
procat --workspace "WORKSPACE_ID" attachment "ATTACHMENT_ID"
procat --workspace "WORKSPACE_ID" download "ATTACHMENT_ID" "DESTINATION_FILE"
procat --workspace "WORKSPACE_ID" delete-attachment "ATTACHMENT_ID"
```

- 上传源路径取用户选定的本地文件。上传会保存副本，返回 `id`、`filename` 和 `sha256`。
- 下载和删除用附件列表里的 `id`。同名附件按大小、上传时间或指纹区分。
- 下载时选择实际输出文件路径，父目录需存在。已存在的文件会返回 `destination_exists`。成功后返回 `path`。
- 删除会移除工作台内的附件副本。成功后用 `attachments` 复查。
- 上传返回 `result_unknown` 时，用 `error.details.recheck` 和附件列表核对文件指纹，再决定后续操作。
