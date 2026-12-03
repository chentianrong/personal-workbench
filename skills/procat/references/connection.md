# 连接工作台

## 1. 确认客户端环境

```text
python --version
python "SCRIPT" --help
```

- `SCRIPT` 是技能中 `scripts/procat.py` 的绝对路径。
- 使用 Python 3.11 或更新版本。若系统的命令为 `python3` 或 `py -3`，用它替换示例中的 `python` 并确认版本。
- REST 客户端使用 Python 标准库。周回顾遇到缺少时区数据时，按 [周回顾的错误处理](weekly.md#时区数据缺失) 安装 `tzdata`。

## 2. 探测已有服务

用户未指定地址时，使用默认端口 8765。

```text
python "SCRIPT" status
```

用户指定地址和目录时，传入已知值。只知道其中一项时，仅传入该项。

```text
python "SCRIPT" --url "http://127.0.0.1:8766" --data-dir "DATA_DIR" status
```

- `--url` 接受本机 `http://127.0.0.1:端口` 或 `http://localhost:端口`。
- `--data-dir` 用来核对服务指向的目标。省略时使用已设置的 `PERSONAL_WORKBENCH_DATA_DIR` 核对。
- 结果包含 `url`、`data_dir`、`today`、`timezone` 和设置 `revision`。将 `url` 和 `data_dir` 带入后续操作。

## 3. 按探测结果继续

- `confirmation_required: true`。向用户展示检测到的地址和目录，确认后在命令中显式传入该实例。
- `workspace_mismatch`。比较错误里的 `expected` 和 `actual`。按用户的目标找正确的实例，或使用正确的数据目录另启实例。重新运行 `status`。
- `service_unavailable`。核对端口。服务确实未运行且用户指定了已有目录或明确要求新建时，按下面的步骤启动。
- `unexpected_service`。这个端口上的服务未通过 ProCat 身份检查。改用实际 ProCat 地址。

## 安装与启动

已有 ProCat 安装时，用其 Python 直接启动。首次安装时，用实际 wheel 路径替换 `WHEEL`，在选定的 Python 环境执行。

```text
python -m pip install "WHEEL"
python -m personal_workbench serve --help
```

用实际数据目录替换 `DATA_DIR`。打开已有工作台时使用现有目录。用户要求新建时使用指定的新目录，`serve` 会初始化它。

```text
python -m personal_workbench serve --data-dir "DATA_DIR" --port 8765 --no-open
```

- `--port` 填可用端口。若已有实例在 8765，给新实例选另一端口。
- `--no-open` 跳过自动打开浏览器。保持服务运行，将它输出的地址传给 `status`，核对返回目录后再操作。
