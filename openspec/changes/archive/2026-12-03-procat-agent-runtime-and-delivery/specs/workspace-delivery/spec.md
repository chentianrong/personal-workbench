## MODIFIED Requirements

### Requirement: 单命令启动本机工作台

Python 发行包 SHALL 同时安装面向智能体的 `procat` 与兼容的 `personal-workbench` 命令。系统 SHALL 继续提供兼容的 `personal-workbench serve` 和 `personal-workbench status`。服务默认绑定 `127.0.0.1:8765`，就绪后打印 URL 并打开浏览器，支持 `--port` 和 `--no-open`。服务默认在后台运行，显式传入 `--foreground` 时在当前终端运行。兼容入口的数据目录优先级 SHALL 为显式参数、`PERSONAL_WORKBENCH_DATA_DIR`、系统用户数据目录。首次成功打开 SHALL 初始化 SQLite、附件目录和 IANA 时区，系统时区不可用时使用 UTC。

#### Scenario: 首次启动与重启

- **WHEN** 用户以显式数据目录启动服务，经 API 保存记录后停止并重新启动
- **THEN** 显式目录优先于环境变量，重启后可读取同一记录和设置，兼容入口的 `status` 显示实际目录、数据库版本和时区

#### Scenario: 指定端口不可用

- **WHEN** 用户通过兼容入口选定的端口已经被使用
- **THEN** 命令以非零状态退出并给出可执行的替代命令

### Requirement: Python 安装与跨平台发行

项目 SHALL 构建包含离线网页及 API 文档资源的纯 Python wheel，并提供可仅用 Python 构建后端重建该 wheel 的 sdist。用户通过 pip 安装后 SHALL 可直接使用 `procat` 和 SDK。设计支持矩阵为 Windows、Linux、macOS 上的 CPython 3.11 至 3.14，以实际验收通过的组合为准。正式 PyPI 发布 SHALL 通过人工触发并使用与直接安装渠道相同的 wheel。

#### Scenario: 在无 Node.js 的环境安装

- **WHEN** 用户在已验收的平台和 Python 版本中以 pip 安装真实 wheel
- **THEN** 可以执行 `procat --version`、导入 SDK、启动界面并离线加载 Web 和 API 文档资源

## ADDED Requirements

### Requirement: 工作台发现与生命周期

`procat workspace` SHALL 提供 `list`、`status`、`init`、`start` 和 `stop`，并支持 JSON 输出。发现和状态查询 SHALL 返回现有工作台的稳定 ID、可读名称及可用运行信息，且不得隐式初始化。状态 SHALL 区分无工作台、未运行、启动中、就绪和启动失败。就绪信息 SHALL 包含工作台时区和当地日期。启动 SHALL 支持按 ID 指定工作台，并以运行身份核对和健康检查作为就绪条件。

#### Scenario: 发现标准目录中的已有工作台

- **WHEN** 已有工作台还未登记且未运行，智能体查询工作台
- **THEN** CLI 识别该工作台，报告稳定 ID 和未运行状态，业务记录仍可供后续启动读取

#### Scenario: 同一工作台重复启动

- **WHEN** 两个调用尝试启动同一工作台，或目标已经就绪
- **THEN** 调用共享同一已核对的实例，最终返回同一工作台 ID

#### Scenario: 默认端口被占用

- **WHEN** 智能体启动已选工作台且默认端口被其他服务占用
- **THEN** `procat workspace start` 使用可用环回端口，返回匹配目标身份的就绪实例或结构化启动错误

#### Scenario: 在 Windows 打开工作台

- **WHEN** 用户通过后台入口打开工作台
- **THEN** Windows 不弹出服务的终端窗口，关闭浏览器后服务继续运行

#### Scenario: 安全退出工作台

- **WHEN** 用户通过设置页或 `procat workspace stop --workspace WORKSPACE_ID` 退出工作台
- **THEN** 目标服务等待正在处理的请求完成后退出，重启可读取已保存的记录

### Requirement: 业务命令绑定工作台

随 SDK 安装的 `procat` SHALL 通过本机 REST API 提供项目、任务、笔记、书签、标签、附件、搜索、设置、备份恢复和周回顾操作。命令 SHALL 支持按工作台 ID 执行、结构化结果和错误，并沿用 REST 的版本前置条件。

#### Scenario: 业务命令遇到实例身份变化

- **WHEN** 目标运行地址实际对应另一个工作台
- **THEN** 命令返回实例身份不匹配错误，另一工作台的记录保持原样

### Requirement: GitHub 发行与本机安装验收

交付 SHALL 同步实现提交到现有 GitHub 仓库，并从同一提交提供可下载的 SDK wheel 和配套 Skill。发行物 SHALL 有可核对的版本、提交和 SHA-256。本机 SHALL 从该发行安装 SDK 与全局 Skill，并验证已有工作台数据可读。

#### Scenario: 从 GitHub 发行安装本机工作台工具

- **WHEN** 发布分支的候选版本通过测试并完成 GitHub 发行
- **THEN** 本机用对应发行物安装后，从仓库外可以运行 `procat` 并发现已有工作台
- **AND** 新智能体会话能加载已安装 Skill，在隔离工作台完成读写验收
