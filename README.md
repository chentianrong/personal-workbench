# ProCat

ProCat 是一个本机工作台。Web 界面、Python SDK 和 HTTP API 共用 SQLite 数据与附件目录。

## 安装与启动

Python 3.11 或更新版本。直接安装发行包时，在项目目录运行以下命令。

```sh
python -m pip install ./dist/personal_workbench-0.1.0-py3-none-any.whl
personal-workbench serve
```

正式版本发布到 PyPI 后，可使用 `python -m pip install personal-workbench`。启动后访问 [ProCat](http://127.0.0.1:8765) 或 [离线 API 文档](http://127.0.0.1:8765/docs)。

```sh
personal-workbench status
personal-workbench serve --data-dir ./my-workbench --port 8766 --no-open
personal-workbench backup ./procat.zip --data-dir ./my-workbench
personal-workbench restore ./procat.zip --into ./restored
```

恢复命令打印新工作台的目录。使用该路径作为 `serve --data-dir` 的参数即可打开。数据目录也可通过 `PERSONAL_WORKBENCH_DATA_DIR` 设置。

## Python SDK

```python
from personal_workbench import Workbench

with Workbench.open("./my-workbench") as wb:
    project = wb.projects.create(name="资料整理")
    task = wb.tasks.create(title="核对目录", project_id=project.id)
    wb.tasks.update(task.id, status="done", expected_revision=task.revision)
```

## HTTP API

下面的命令读取任务。版本化写入使用资源响应中的强 `ETag` 作为 `If-Match`，所有写请求携带公开请求头 `X-Workbench-Request: 1`。

```sh
curl http://127.0.0.1:8765/api/v1/tasks
curl -X POST -H 'Content-Type: application/json' -H 'X-Workbench-Request: 1' \
  -d '{"title":"核对目录"}' http://127.0.0.1:8765/api/v1/tasks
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
