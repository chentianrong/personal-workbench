# 安装与启动

## 检查命令

运行 `procat --version`。若 PATH 中没有，检查 `python`、Windows 的 `py -3`、macOS/Linux 的 `python3` 或当前已知的虚拟环境。

```text
python -m pip show personal-workbench
python -m personal_workbench.procat --version
```

选择能成功运行模块的解释器。PATH 暂时缺少入口时，下面各参考中的 `procat` 可替换为该解释器的 `-m personal_workbench.procat`。只有确认 SDK 不存在或版本不支持所需命令时，才进入安装流程。

## 安装工作台

用户明确要求「安装工作台」即授权安装、初始化或复用、启动和验证。普通业务请求遇到首次缺少 SDK 时，询问是否先安装。用户同意后继续原请求。

1. 用 `python --version` 核对 Python 3.11 或以上。选择已有可用的 Python 用户环境或为 ProCat 建立虚拟环境。
2. 从 [GitHub Releases](https://github.com/chentianrong/personal-workbench/releases) 获取与 Skill 版本匹配的 wheel 和 `SHA256SUMS.txt`。私有仓库使用已登录的 GitHub 工具下载。将 `VERSION_TAG` 替换为 Skill 的版本标签，执行 `gh release download VERSION_TAG --repo chentianrong/personal-workbench --pattern "*.whl" --pattern "SHA256SUMS.txt" --dir procat-download`。该版本尚无发行物时，使用用户提供的同版本构建包。
3. 对照 `SHA256SUMS.txt` 校验 wheel。PowerShell 用 `Get-FileHash -Algorithm SHA256 "WHEEL_PATH"`，macOS/Linux 用 `shasum -a 256 "WHEEL_PATH"`。将路径替换为下载文件的实际路径，再运行 `python -m pip install "WHEEL_PATH"` 和 `procat --version`。如更换了 Python 环境，用该环境的解释器和入口继续。
4. 运行 `procat workspace list --json`。已有匹配工作台时复用。没有工作台且用户要求创建时，运行 `procat workspace init --json`。若 `errors` 显示原有目录损坏或不兼容，先核对错误。
5. 使用返回的 `id` 执行 `procat workspace start --workspace "WORKSPACE_ID" --json`。返回 `ready` 后报告工作台名称和可打开的 `url`。

SDK 的 Python 依赖随 pip 安装。已安装的 wheel 包含界面和 API 文档资源。

## 发现与状态

```text
procat workspace list --json
procat workspace status --json
procat workspace status --workspace "WORKSPACE_ID" --json
```

- `list` 返回 `items`、`status` 和发现过程的 `errors`。单个工作台的 `status` 返回该项，未选目标且有多个候选时返回 `items`。
- `none` 表示当前无法发现工作台。若用户预期已有数据，用名称或来源澄清。
- `default` 是系统个人工作台目录，`configured` 是用户级设置指定的位置，`registered` 是曾识别的目录，`running` 是正在运行的实例，`restore` 是恢复副本。根据意图选择。列表和状态查询只读取发现信息。
- `start` 等待实例身份与健康检查通过，并复用已就绪的实例。默认端口被占用时会尝试其他环回端口。
- `start` 返回错误时，重新执行目标的 `status`。遇到 `workspace_mismatch` 时重新发现和选定目标。持续失败时汇报工作台名称、错误和已确认的状态。
- 就绪结果的 `today` 和 `timezone` 用来处理「明天」「这周五」等日期。 `revision` 是设置修订号。

## 打开与退出

```text
procat workspace start --workspace "WORKSPACE_ID" --open
procat workspace stop --workspace "WORKSPACE_ID" --json
```

- 用户要求打开时加 `--open`，在服务就绪后打开浏览器。关闭浏览器页面后，服务仍在后台运行。
- 用户要求退出时，用已选工作台的 ID 执行 `stop`。它等待当前请求结束并确认服务停止。已停止时返回 `already_stopped: true`。
- 若返回 `stop_timeout`，用 `workspace status` 复查，报告实际状态。旧版服务返回 `stop_unsupported` 时，通过原启动终端正常退出并用新版重新启动。
