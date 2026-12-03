## Why

用户通过自然语言使用 ProCat。当前 Skill 需要自行组合客户端脚本、服务端口和数据目录，已安装但未运行的工作台也缺少统一的发现与启动入口。此次变更把这些操作交给随 SDK 安装的 `procat` 命令，并以 GitHub 同步和本机安装验证完整交付。

## What Changes

- Python 发行包一并安装 `procat`。新增工作台发现、只读状态、明确初始化和启动命令，供智能体使用。
- 将 Skill 内置脚本的业务命令迁入 `procat`。命令绑定工作台 ID，通过本机 REST API 查询和变更数据，并返回结构化结果。
- 按用户意图重写整套 `procat` Skill。普通用户开口即可操作，智能体自行发现目标、解析日期和修订号，并判断是否需要澄清。
- 按仓库分支流程同步实现到现有 GitHub 仓库，提供对应版本的可安装 wheel。用同一份 wheel 更新本机 SDK，安装同一版本的全局 Skill，从仓库外验收。

## Capabilities

### New Capabilities

### Modified Capabilities

- `workspace-delivery`：提供随 SDK 安装的 `procat`、工作台生命周期、业务管理命令和 GitHub 发行物。
- `procat-agent-skill`：用自然语言驱动工作台安装启动和业务操作，交付与 SDK 版本匹配的全局 Skill。

## Impact

- `pyproject.toml`、SDK CLI、本机服务的工作台身份与发现能力、`skills/procat/`、发行文档和验收用例。
- 兼容已有工作台数据、Python SDK 和 REST 调用方。原 `personal-workbench` 命令作为过渡别名，新 Skill 统一使用 `procat`。
- 同步目标为现有 GitHub `origin`。交付验收覆盖 GitHub 提交与发行物、本机命令可用、全局 Skill 加载和既有数据可读。
