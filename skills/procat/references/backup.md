# 备份与恢复

`SCRIPT` 是脚本绝对路径。`URL` 和 `DATA_DIR` 使用正在运行的 ProCat 实例的 `status` 返回值。

## 导出 ZIP

选择尚不存在的 `OUTPUT_ZIP`，其父目录须已存在。

```text
python "SCRIPT" --url "URL" --data-dir "DATA_DIR" backup "OUTPUT_ZIP"
```

成功后提供返回的 `path`。

## 从 ZIP 恢复

1. 将现有 ProCat 备份文件的绝对路径作为 `INPUT_ZIP`。

   ```text
   python "SCRIPT" --url "URL" --data-dir "DATA_DIR" restore-workspace "INPUT_ZIP"
   ```

2. 返回的 `data_dir` 是实际恢复目录。服务在当前数据目录旁的 `personal-workbench-restores` 下创建独立工作台。交付该路径及响应中的 `launch_args`。
3. 用户要求打开或验证恢复结果时，换一个可用端口启动，用实际路径替换 `RESTORED_DATA_DIR`，再核对 `status`。

   ```text
   python -m personal_workbench serve --data-dir "RESTORED_DATA_DIR" --port 8766 --no-open
   python "SCRIPT" --url "http://127.0.0.1:8766" --data-dir "RESTORED_DATA_DIR" status
   ```

若收到 `result_unknown`，按 `error.details.candidate_directories` 查找可能已生成的工作台，再判断是否需重试。
