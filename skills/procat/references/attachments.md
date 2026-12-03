# 处理附件

`SCRIPT` 是脚本绝对路径。`URL` 和 `DATA_DIR` 使用 `status` 的返回值。文件路径加引号。

## 1. 定位父条目和附件

用 [查询记录](api.md) 定位笔记或书签。`RESOURCE` 填 `notes` 或 `bookmarks`，`ENTRY_ID` 填父条目的 ID。

```text
python "SCRIPT" --url "URL" --data-dir "DATA_DIR" attachments RESOURCE "ENTRY_ID"
```

列表中用 `filename`、`size_bytes` 或 `created_at` 区分同名文件。要查看详情、下载或删除时，使用附件自己的 `id` 作为 `ATTACHMENT_ID`。

## 2. 执行指定操作

**上传**。`INPUT_FILE` 为现有本地文件。ProCat 0.1.0 的上限是 100 MiB。

```text
python "SCRIPT" --url "URL" --data-dir "DATA_DIR" upload RESOURCE "ENTRY_ID" "INPUT_FILE"
```

核对 `filename` 和 `size_bytes`，需要比对内容时用 `sha256`。遇到 `result_unknown` 先核对 `error.details.recheck`。

**查看详情或下载**。`OUTPUT_FILE` 为新文件，父目录须存在。

```text
python "SCRIPT" --url "URL" --data-dir "DATA_DIR" attachment "ATTACHMENT_ID"
python "SCRIPT" --url "URL" --data-dir "DATA_DIR" download "ATTACHMENT_ID" "OUTPUT_FILE"
```

下载成功后提供返回的 `path`。

**删除**。使用用户指定的附件 ID。

```text
python "SCRIPT" --url "URL" --data-dir "DATA_DIR" delete-attachment "ATTACHMENT_ID"
```

命令成功时，核对返回的 `deleted`。
