# ProCat

ProCat 是一个本机工作台。Web 界面、Python SDK 和 HTTP API 共用 SQLite 数据与附件目录。

## 安装与启动

使用 Python 3.11 或更新版本。从 [GitHub Releases](https://github.com/chentianrong/personal-workbench/releases) 下载 wheel 和校验文件，核对 SHA-256 后安装。

```sh
python -m pip install personal_workbench-0.2.3-py3-none-any.whl
procat --version
procat workspace list --json
```

首次使用可运行 `procat workspace init --json`。从发现或初始化结果获取工作台 ID，运行 `procat workspace start --workspace "WORKSPACE_ID" --open`，即可在浏览器中打开。服务会在后台常驻。可在设置页选择「退出工作台」，也可运行 `procat workspace stop --workspace "WORKSPACE_ID" --json`，等待服务安全退出。离线 API 文档位于工作台地址的 `/docs`。

智能体可使用同一发行版的 [ProCat Skill](skills/procat/SKILL.md)。以下旧命令仍可使用。

```sh
personal-workbench status
personal-workbench serve --data-dir ./my-workbench --port 8766 --no-open
personal-workbench backup ./procat.zip --data-dir ./my-workbench
personal-workbench restore ./procat.zip --into ./restored
```

恢复命令打印新工作台的目录。使用该路径作为 `serve --data-dir` 的参数即可打开。数据目录也可通过 `PERSONAL_WORKBENCH_DATA_DIR` 设置。

`personal-workbench serve` 默认在后台启动。需要在当前终端查看服务日志时，显式传入 `--foreground`。

## Python SDK

```python
from personal_workbench import Workbench

with Workbench.open("./my-workbench") as wb:
    project = wb.projects.create(name="资料整理")
    task = wb.tasks.create(title="核对目录", status="todo", priority="low", project_id=project.id)
    wb.tasks.update(task.id, status="done", expected_revision=task.revision)
```

## HTTP API

下面的命令读取任务。版本化写入使用资源响应中的强 `ETag` 作为 `If-Match`，所有写请求携带公开请求头 `X-Workbench-Request: 1`。

```sh
curl http://127.0.0.1:8765/api/v1/tasks
curl -X POST -H 'Content-Type: application/json' -H 'X-Workbench-Request: 1' \
  -d '{"title":"核对目录","status":"todo","priority":"low"}' http://127.0.0.1:8765/api/v1/tasks
```

## 构建与验证

```sh
npm --prefix web ci
npm --prefix web run build
python -m pip install -e ".[test]"
python -m pytest
python -m build
```

浏览器验收使用 `npx --prefix web playwright install chromium` 安装 Chromium，然后运行 `npm --prefix web test`。可用 `PROCAT_PYTHON` 指定已安装 ProCat 的 Python，用 `PROCAT_CHROME` 指定已有 Chromium 或 Chrome。

[发行验收流程](.github/workflows/release.yml)验证 wheel、从 sdist 重建、平台矩阵和双向 ZIP 恢复。只有显式触发并选择发布时，工作流才会尝试通过 PyPI Trusted Publishing 上传。
