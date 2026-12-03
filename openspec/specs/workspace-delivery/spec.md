# workspace-delivery Specification

## Purpose

让个人用户从一个 Python 发行包安装和启动 ProCat，通过浏览器、Python 脚本和本机 HTTP 客户端管理同一个工作台，并在重启后保留业务数据与配置。

## Requirements

### Requirement: 单命令启动本机工作台

Python 发行包 SHALL 同时安装面向智能体的 `procat` 与兼容的 `personal-workbench` 命令。系统 SHALL 继续提供兼容的 `personal-workbench serve` 和 `personal-workbench status`。服务默认绑定 `127.0.0.1:8765`，就绪后打印 URL 并打开浏览器，支持 `--port` 和 `--no-open`。服务默认在后台运行，显式传入 `--foreground` 时在当前终端运行。兼容入口的数据目录优先级 SHALL 为显式参数、`PERSONAL_WORKBENCH_DATA_DIR`、系统用户数据目录。首次成功打开 SHALL 初始化 SQLite、附件目录和 IANA 时区，系统时区不可用时使用 UTC。

#### Scenario: 首次启动与重启

- **WHEN** 用户以显式数据目录启动服务，经 API 保存记录后停止并重新启动
- **THEN** 显式目录优先于环境变量，重启后可读取同一记录和设置，兼容入口的 `status` 显示实际目录、数据库版本和时区

#### Scenario: 指定端口不可用

- **WHEN** 用户通过兼容入口选定的端口已经被使用
- **THEN** 命令以非零状态退出并给出可执行的替代命令

### Requirement: 共享 Python 和 HTTP 契约

系统 SHALL 通过 `personal_workbench.Workbench.open()` 提供可用作上下文管理器的类型化 Python API，并通过 `/api/v1` 提供 HTTP API。两者 SHALL 共享记录、过滤语义、校验及稳定错误码。服务 SHALL 暴露 `/api/v1/health`、`/api/v1/openapi.json` 和离线 `/docs`。公共 ID 使用 UUID，记录时间使用 UTC RFC 3339，编辑版本从 1 开始递增。通用列表 SHALL 返回 `items`、`total` 和 `next_offset`，默认页长 50，上限 200，同一页的总数和记录来自同一快照。默认按修改时间降序、ID 升序，所有排序均以 ID 打破平局。

#### Scenario: 跨客户端读取与更新
- **WHEN** Python 客户端创建任务且 HTTP 客户端读取并更新该记录
- **THEN** 两个客户端观察到同一 ID 和字段，Python 再次读取时获得更新后的内容及版本

#### Scenario: 读取末页
- **WHEN** 请求成功且所返回页已覆盖最后一条匹配记录
- **THEN** `total` 统计所有匹配记录，`next_offset` 为 `null`

### Requirement: 版本校验与错误响应

系统 SHALL 为可编辑记录提供版本前置条件，Python 使用 `expected_revision`，HTTP 使用数字版本形式的强 `ETag` 与 `If-Match`。HTTP 创建、常规读取或更新、删除分别返回 201、200、204。HTTP 缺失版本返回 428，过期版本返回 412，占用超时返回带可重试错误码 `storage_busy` 的 503。错误 SHALL 使用包含 `code`、`message` 和可选 `details` 的对象。补丁省略字段时保留原值，只有可空字段接受显式 `null`。

#### Scenario: 第二个客户端提交旧版本
- **WHEN** 两个客户端读取同一记录，其中一个成功保存后另一个携带旧版本提交
- **THEN** 第二次保存因版本冲突失败，报告当前版本并保留第一次保存的结果

#### Scenario: 数据目录版本不受支持
- **WHEN** 已就绪的工作台使用高于当前 SDK 支持的数据库版本
- **THEN** 返回 `schema_incompatible`，现有数据保持可供兼容版本使用

### Requirement: 无鉴权本机请求约定

服务 SHALL 仅监听 IPv4 环回地址，以同一源提供页面、资源和 API。系统 SHALL 校验请求 Host 与存在的 Origin，写请求须携带公开约定 `X-Workbench-Request: 1`。系统 MUST NOT 要求账号、密码、会话或令牌。未知 API 和静态资源 SHALL 返回 404。常规请求日志 SHALL 记录路由模板、状态和耗时，省略业务正文、查询词和物理附件路径。

#### Scenario: 离线 API 文档发起写请求
- **WHEN** 用户断开网络并从本机 `/docs` 调用写接口
- **THEN** 文档完整加载并自动补齐约定请求头，接口按正常业务规则响应

#### Scenario: 非法来源发送写请求
- **WHEN** 请求使用未允许的 Host 或 Origin，或缺少写请求约定头
- **THEN** HTTP 层拒绝请求，工作台数据保持原样

### Requirement: Python 安装与跨平台发行

项目 SHALL 构建包含离线网页及 API 文档资源的纯 Python wheel，并提供可仅用 Python 构建后端重建该 wheel 的 sdist。用户通过 pip 安装后 SHALL 可直接使用 `procat` 和 SDK。设计支持矩阵为 Windows、Linux、macOS 上的 CPython 3.11 至 3.14，以实际验收通过的组合为准。正式 PyPI 发布 SHALL 通过人工触发并使用与直接安装渠道相同的 wheel。

#### Scenario: 在无 Node.js 的环境安装

- **WHEN** 用户在已验收的平台和 Python 版本中以 pip 安装真实 wheel
- **THEN** 可以执行 `procat --version`、导入 SDK、启动界面并离线加载 Web 和 API 文档资源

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
