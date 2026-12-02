# Personal Workbench Python SDK 设计文档

状态：首版设计。本文中的接口、上限和版本号用于指导实现与验收。

## 1. 目标与范围

Personal Workbench 面向在自己电脑上管理项目、任务和资料的个人用户。一个 Python 发行包交付 Web 界面、本机 HTTP 服务、SQLite 存储和可直接导入的 Python API。Web、命令行和脚本可以同时使用同一个工作台。

- **任务管理**覆盖独立任务、项目任务、未开始／进行中／已完成、优先级、截止日期、首页和已完成任务归档。
- **资料管理**覆盖 Markdown 笔记、书签、标签、关键词搜索和本地附件。笔记和书签可独立保存，也可归入一个项目。
- **项目生命周期**覆盖归档、恢复和移除。移除项目后，任务解除项目归属，资料回到知识库，附件随资料保留。
- **数据管理**覆盖整库备份与恢复，备份随用户迁移到其他系统，恢复到新的数据目录。
- **发行**覆盖 PyPI 安装与直接安装 wheel，支持 Windows、Linux、macOS。

首版范围为本机单用户。远程自托管、多人协作、子任务、看板、重复任务、提醒、网页正文抓取、自定义字段和批量记录导入属于后续版本。

## 2. 安装、启动与目录

发行包名和 CLI 命令暂定为 `personal-workbench`，Python 导入名为 `personal_workbench`。首次正式发布前核验 PyPI 包名和发布权限。PyPI 发行后的启动流程如下。

```sh
python -m pip install personal-workbench
personal-workbench serve
```

直接安装时，将第一条命令替换为 `python -m pip install ./personal_workbench-0.1.0-py3-none-any.whl`。推荐支持 CPython 3.11 至 3.14，以发行矩阵的通过结果为准。用户环境只需 Python 和 pip。前端在发行之前构建并随包分发。

- `personal-workbench serve` 默认绑定 `127.0.0.1:8765`，服务就绪后打开浏览器并打印 URL。`--port` 可显式选择端口，`--no-open` 用于无浏览器或自动化环境。端口冲突时输出可执行的替代命令并返回非零退出码。
- 数据目录优先取显式 `--data-dir PATH` 或 Python 的 `data_dir` 参数，其次读取 `PERSONAL_WORKBENCH_DATA_DIR`，最后用 `platformdirs` 解析当前用户的应用数据目录。数据目录必须在一台机器的本地文件系统上。
- 首次打开自动创建数据库和附件目录，后续打开应用版本兼容的数据库迁移。`personal-workbench status` 输出实际数据目录、数据库版本和工作台时区，便于脚本确认路径。
- `personal-workbench backup <archive.zip>` 将当前工作台备份到指定文件。`personal-workbench restore <archive.zip> --into <parent>` 在 `parent` 下生成一个新的工作台目录，成功后打印路径。可通过 `personal-workbench serve --data-dir <restored-dir>` 检查或使用恢复的数据。

```text
<data-dir>/
  workspace.json          # 工作台标识与目录格式版本
  workbench.sqlite3       # 业务数据、配置、数据库迁移版本
  objects/                # 已保存的附件原始字节
  tmp/                    # 上传、备份、恢复的临时工作目录
  workbench.lock          # 跨进程数据操作的锁文件
```

## 3. 系统架构

```mermaid
flowchart LR
    Browser[Web 前端] --> HTTP[FastAPI /api/v1]
    Script[外部脚本] --> HTTP
    Python[进程内 Python API] --> Services[应用服务]
    CLI[命令行] --> Services
    HTTP --> Services
    Services --> SQLite[(SQLite)]
    Services --> Objects[本地附件目录]
    Services --> Archive[备份 ZIP]
```

- FastAPI 和 Uvicorn 提供单进程本机 HTTP 服务。FastAPI 负责请求解析、OpenAPI 契约和 HTTP 错误映射。同步 SQLite 和文件 I/O 在工作线程中执行。
- 前端采用 TypeScript、Preact 和 Vite。产物作为 Python 包资源从同一源提供，静态文件和 `/docs` 所需资源一并离线交付。应用路由回退仅用于前端页面，未知的 API 和静态资源路径仍返回 404。
- `personal_workbench.Workbench` 是进程内入口。命令行、Python API 与 HTTP 适配层调用同一个应用服务，业务规则、筛选、事务和错误分类均在服务层定义。
- 持久化使用标准库 `sqlite3`、带编号的 SQL 迁移和普通文件。DTO 使用 Pydantic，`platformdirs` 解析平台路径，`portalocker` 协调进程锁，`tzlocal` 和 `tzdata` 支持时区。

## 4. Web 界面与交互

- **首页**默认展示活跃项目和独立任务中的未完成任务。「进行中」包含今天到期、未来到期和无期限任务，今日到期的任务带同名标签。「已逾期」包含期限早于工作台当天的任务。月历可翻月并按确切截止日期筛选两个区块，也可清除筛选。
- **独立任务**默认显示未归入项目的未完成任务。选择「已完成」可查看并重新打开已完成的独立任务。快速录入只要求标题，提交后仍可继续录入。支持把任务移入项目、编辑、完成和删除。
- **项目**显示活跃项目。项目详情将未完成任务与资料分为两个视图，保留共同的项目上下文。项目菜单提供归档与移除，归档列表提供恢复。移除确认显示将解除项目归属的任务数，以及将列入知识库的资料数。
- **归档**提供「归档任务」和「归档项目」页签。任务完成后进入「归档任务」并保留所属项目。重新打开后按项目归属和截止日期重新出现在相应列表。来自归档项目的任务可查看，恢复项目后可重新打开。
- **知识库**默认显示独立资料和活跃项目中的资料。支持按资料类型、项目和标签筛选，编辑 Markdown 及预览、编辑书签和备注、上传及下载附件。资料详情可查看或修改所属项目。
- **全局搜索**覆盖项目、任务、笔记和书签，结果显示记录类型与所属项目。「包含归档」同时纳入已完成任务和归档项目内容。
- **设置**显示实际数据目录和工作台时区，提供备份下载和恢复上传。恢复成功后显示新目录和对应启动命令，当前窗口继续使用当前工作台。

宽屏采用窄侧栏与列表／详情布局，窄屏以单列渲染。主要操作可使用键盘完成，焦点、表单错误、上传进度、空态和失败后的重试均有可辨识反馈。编辑采用显式保存，保存冲突保留本地草稿并提示重新加载记录。对删除资料或附件等不可逆操作显示具体对象与操作后果。

顶栏返回按钮和浏览器前进／后退共用页面访问历史。回到列表时恢复对应的筛选、页签和滚动位置。任务及资料详情继续通过抽屉打开，关闭后返回所在列表。

Web 以可扫描的列表与编辑表单为主。中性色用于背景和分隔线，强调色用于当前导航与主操作。任务状态和优先级保留文字标签。中文界面使用系统字体和系统中文字体回退，避免离线加载第三方字体。

## 5. 领域模型与规则

所有公开记录 ID 使用 UUID 字符串。创建与更新时间以 UTC 的 RFC 3339 格式序列化。可编辑记录提供单调递增的 `revision`，创建时为 `1`。以下列出首版字段，未标为可空的业务字段为必填或具有默认值。

- `projects` 保存 `id`、`name`、`description`、`archived_at`、`revision` 和时间戳。`archived_at` 可空。
- `tasks` 保存 `id`、可空 `project_id`、`title`、`description`、`status`、`priority`、可空 `due_date`、可空 `completed_at`、`revision` 和时间戳。
- `entries` 保存 `id`、`kind`、可空 `project_id`、`title`、`body`、`url`、`revision` 和时间戳。笔记的 `body` 为 Markdown，`url` 为空。书签的 `url` 为 HTTP 或 HTTPS 地址，`body` 为备注。`kind` 在创建后固定。
- `tags` 保存 `id`、展示 `name`、唯一的 `normalized_name`、`revision` 和时间戳。`entry_tags` 用 `(entry_id, tag_id)` 主键保证单一关联，同一个标签可用于笔记和书签。
- `attachments` 保存 `id`、`entry_id`、原始 `filename`、声明的 `media_type`、`size_bytes`、`sha256` 和 `created_at`。物理路径由附件 UUID 推导，原始文件名用于界面和下载。
- `settings` 保存工作台的 IANA `timezone` 和配置 `revision`。首次初始化记录系统时区，系统时区无法解析时采用 UTC，用户可以在设置中更改。

### 任务

- `status` 取 `todo`、`in_progress`、`done`，分别显示为「未开始」「进行中」「已完成」，缺省为 `todo`。三个状态可以互相切换。首次进入 `done` 记录 `completed_at`，重复提交相同状态保留完成时间，重新打开清除完成时间。
- `priority` 取 `none`、`low`、`medium`、`high`，缺省为 `none`。`due_date` 是 `YYYY-MM-DD` 本地日历日期。
- API 的今日视图选中截止日期等于工作台当前日期的未完成任务，逾期视图选中更早的未完成任务。首页的「进行中」也包含未设期限的任务。一次查询从同一次时钟读取计算日期，跨午夜时，Web 切回窗口或重新请求后刷新。

### 项目与资料

- 活跃项目和独立记录出现在日常列表。归档保留项目、任务、资料和附件的关系，显式打开归档项目可以阅读和下载。恢复后按常规规则重新显示。
- 归档内容的任务、资料及附件写操作返回 `project_archived`。允许重命名全局标签，归档资料随引用显示其新名称。删除仍被归档资料引用的标签返回 `tag_in_use_by_archived_entry`。
- 项目可从活跃或归档状态移除。一个事务将其任务与资料的 `project_id` 置空，增加受影响记录的版本并更新修改时间，然后删除项目。任务的状态与期限、标签关系和附件关联继续有效。
- 删除笔记或书签在同一事务删除标签关系和附件元数据。已经解除引用的附件随后清理。删除标签时清除允许修改的资料关联并更新这些资料的版本。
- 标签去除首尾空白后保留展示名称。唯一键由 Unicode NFC 与 `casefold()` 规范化生成。标签重名返回冲突。书签保存用户提供的 URL，操作服务无需联网抓取，允许保存相同 URL 的不同条目。

### 校验、筛选与搜索

- 项目名和标题去除首尾空白后必须非空，上限为 200 个 Unicode 字符。标签名上限为 64 个字符，书签 URL 上限为 4096 个字符。备注和 Markdown 上限为 1 MiB UTF-8。单附件默认上限为 100 MiB。
- 列表使用 `offset` 和 `limit`，`limit` 默认 50、上限 200，响应为 `items`、`total`、`next_offset`，最后一页的 `next_offset` 为 `null`。列表总数和页内容在同一读取事务生成。并发编辑可导致两次翻页之间的记录移动。
- 默认列表按 `updated_at DESC, id ASC` 排序。今天、逾期列表按截止日期升序、优先级降序、ID 升序。提供定义好的排序字段和方向，始终以 ID 作为最终排序键。
- 关键词采用 Unicode NFC、`casefold()` 和字面子串匹配。多个空白分隔的关键词按 AND 匹配，每个关键词可出现在任一可搜索字段中。项目和任务搜索标题与描述，笔记搜索标题、Markdown 与标签，书签还搜索 URL。结果默认按修改时间排列，可按记录类型、项目、标签和归档范围筛选。
- 首版在 SQLite 中使用参数化查询和规范化搜索字段。字段会随资源写入更新，标签通过关联查询匹配。验收涵盖 1 万条记录的常用搜索，附件正文和二进制文件可通过资料详情查阅。

## 6. SQLite、并发与附件

- 启用 `foreign_keys=ON`、WAL、`synchronous=FULL` 和 5 秒 `busy_timeout`。每个服务操作使用独立连接，写操作用 `BEGIN IMMEDIATE`，读取事务保持短小。UI、多线程和不同 Python 进程使用统一的存储入口。
- 为任务的 `(project_id, status, due_date)`、`(status, due_date)`，资料的 `(kind, project_id, updated_at)`，标签反查的 `(tag_id, entry_id)` 及附件的 `entry_id` 建立索引。数据库约束覆盖外键、枚举、可空字段和唯一键。项目删除的业务逻辑先解除关联，数据库限制仍被引用的项目删除。资料删除可级联删除关联和附件元数据。
- 数据目录内的跨进程锁串行化应用写入、迁移、附件文件操作和备份。涉及 SQLite 写入的操作总是先取文件锁，再开启 SQLite 事务。锁等待超时返回可重试的 `storage_busy`。使用同一操作系统账号与 SDK 存储入口进行协调。
- 上传流先写入同一数据卷的独占临时文件，边读边核对大小和计算 SHA-256。取得锁后重新检查所属资料，把字节发布到由 UUID 决定的物理路径，再提交附件元数据。完整对象的写入先于元数据提交。
- 删除先提交元数据变更，再尝试清理文件。若上传发布后数据库提交失败，或删除后清理失败，启动或后续维护会在锁内清除无引用对象。每次清理会跳过正在使用的临时上传文件。已引用对象缺失时返回 `attachment_missing`，备份失败并报告关联 ID。
- 下载在锁内检查元数据并将原始字节复制到受管临时文件。生成下载响应后释放数据锁，临时文件在请求或 Python 流结束时清理。这样 Windows 上删除原对象的操作无需等待浏览器完成下载。
- 下载统一使用安全的 `Content-Disposition: attachment` 和 UTF-8 文件名编码，数据类型发送为 `application/octet-stream`。路径分隔符、换行等非法字符不得进入下载头。存储路径使用 UUID，原始 Unicode 文件名随元数据保存。
- 升级前检查迁移版本。每个迁移在事务内执行，验证后更新版本号，失败则回滚。旧 SDK 打开更新版本的库时返回 `schema_incompatible`。迁移和规范化策略可用固定历史数据库夹具测试。

## 7. Python SDK 与 HTTP API

### Python SDK

`Workbench.open(data_dir=None)` 打开或初始化本机工作台，返回可用作上下文管理器的实例。创建、读取和列表操作返回类型化对象或分页对象。业务参数以关键字传递，日期采用 `datetime.date`，路径支持 `str` 与 `PathLike`。

```python
from datetime import date
from personal_workbench import Workbench

with Workbench.open() as wb:
    project = wb.projects.create(name="个人工作台")
    task = wb.tasks.create(
        title="核对首版设计",
        project_id=project.id,
        due_date=date(2026, 12, 2),
    )
    wb.tasks.update(task.id, status="done", expected_revision=task.revision)
    note = wb.notes.create(title="接口约定", body="# API", project_id=project.id)
    wb.attachments.upload("note", note.id, "接口草稿.pdf")
    wb.backup("workbench.zip")

restored_dir = Workbench.restore("workbench.zip", into="restored-workbenches")
```

- `projects` 提供 `create`、`get`、`list`、`update`、`archive`、`restore`、`delete`。`tasks`、`notes`、`bookmarks` 和 `tags` 提供各自 CRUD 与 `list`。
- `attachments` 提供 `upload(kind, entry_id, source, ...)`、`list(kind, entry_id, ...)`、`get(attachment_id)`、`open(attachment_id)` 和 `delete(attachment_id)`。`source` 可为路径或二进制流。流式上传时必须指定文件名。`get` 返回附件元数据，`open` 返回可关闭的二进制流。
- `search(query, ...)` 返回统一的搜索结果。`settings.get()`、`settings.update(...)` 读写配置。`backup(destination)` 写出完整 ZIP 并返回路径，目标文件已存在时返回冲突。`Workbench.restore(source, *, into)` 返回新工作台路径。
- SDK 抛出有类型的 `WorkbenchError` 子类，并提供稳定的 `code` 和可选 `details`。业务服务负责相同的输入验证，包括版本冲突和归档约束。

### HTTP API

服务地址默认为 `http://127.0.0.1:8765`。业务路由位于 `/api/v1`，OpenAPI 定义位于 `/api/v1/openapi.json`，交互文档位于 `/docs`。

- `GET /api/v1/health` 返回服务就绪状态。`GET /api/v1/settings` 读取工作台配置，`PATCH /api/v1/settings` 更新时区。
- `GET|POST /api/v1/projects` 支持列表和创建。`GET|PATCH|DELETE /api/v1/projects/{id}` 支持详情、编辑和移除。`POST /api/v1/projects/{id}/archive` 与 `POST /api/v1/projects/{id}/restore` 管理项目状态。
- `GET|POST /api/v1/tasks`、`/api/v1/notes`、`/api/v1/bookmarks`、`/api/v1/tags` 支持列表和创建。各自的 `/{id}` 支持 `GET|PATCH|DELETE`。笔记和书签创建与更新可通过 `tag_ids` 一次提交完整标签集合。
- 任务列表支持 `view=all|inbox|today|overdue`、`project_id`、`status`、`priority`、含边界的 `due_from` 和 `due_to`，以及 `include_archived`。`view=inbox` 表示独立任务。笔记、书签列表支持 `project_id`、`unassigned`、`tag_id` 和 `include_archived`。`include_archived` 默认为 `false`，归档项目详情显式请求 `project_id` 和 `include_archived=true`。同一列表里的筛选条件取交集。今日与逾期仅包含活跃项目及独立任务中的未完成任务。
- `GET|POST /api/v1/notes/{id}/attachments` 和 `GET|POST /api/v1/bookmarks/{id}/attachments` 支持附件列表和上传，上传使用 `multipart/form-data` 的 `file` 字段。`GET /api/v1/attachments/{id}` 读元数据，`GET /api/v1/attachments/{id}/content` 下载，`DELETE /api/v1/attachments/{id}` 删除。
- `GET /api/v1/search?q=...` 搜索。参数包括 `kind`、`project_id`、`tag_id`、`include_archived` 和通用分页参数，空查询返回验证错误。
- `POST /api/v1/backups` 创建备份并把 ZIP 作为下载返回。`POST /api/v1/restores` 接收 `multipart/form-data` 的 `file`，成功时返回 `201` 和生成的 `data_dir`。HTTP 恢复目录由服务选择，在当前数据目录之外的同级 `personal-workbench-restores` 目录下生成。备份和恢复的 HTTP 请求以字节流传输数据，目标目录选择通过本机 CLI 或 Python API 完成。

创建资源返回 `201`，普通读取和更新返回 `200`，删除返回 `204`。列表、详情、更新及状态转换返回的资源携带 `revision`。单资源响应提供以版本为值的强 `ETag`，例如 `"3"`。支持版本的资源在编辑、删除和状态转换时要求 Python 的 `expected_revision` 或 HTTP 的 `If-Match: "3"`。缺少 HTTP 前置条件返回 `428`，版本过期返回 `412`。附件字节是不可变对象，按附件 ID 读取和删除。

`PATCH` 中省略字段代表保留原值，显式 `null` 只用于可空字段，空 `tag_ids` 表示清除标签集合。项目归档或恢复对当前状态重复提交时，版本匹配即可返回现有结果。创建请求重复发送可能产生多个 ID，客户端超时后应通过列表核对创建结果。

```json
{"error":{"code":"revision_conflict","message":"The record has changed.","details":{"current_revision":4}}}
```

- `404` 用于资源不存在或 URL 不存在，`409` 用于归档规则、标签重名等状态冲突，`412` 用于记录版本冲突，`413` 用于超出上传上限，`415` 用于内容类型错误，`422` 用于字段或备份格式验证失败，`428` 用于缺少版本前置条件，`503` 用于可重试的存储繁忙。
- 数据损坏和底层故障返回稳定的 `5xx` 错误码，诊断日志可通过 CLI 查看。HTTP 日志记录路由模板、状态和耗时，业务正文、查询词和物理附件路径不进入常规请求日志。

### 本机访问约定

服务固定绑定 IPv4 环回地址。浏览器页面、资源和 API 同源。没有账号、会话、密码和令牌。HTTP 适配层校验 `Host` 和请求源，只接受本机地址及当前端口，禁止跨源访问。写请求要求固定的 `X-Workbench-Request: 1` 请求头，浏览器附带 `Origin` 时必须匹配当前源。该头是公开的请求约定，脚本可直接发送，用于阻止外部网页以普通表单发出写操作。

```sh
curl http://127.0.0.1:8765/api/v1/tasks
curl -X POST -H 'X-Workbench-Request: 1' -H 'Content-Type: application/json' -d '{"title":"Review design"}' http://127.0.0.1:8765/api/v1/tasks
```

Markdown 预览关闭原始 HTML，只保留允许的元素和链接协议。外链由用户操作打开，预览可引用当前资料中的受管图片，远程图片以可点击链接展示。附件下载设置 `nosniff`。本机进程和当前 OS 用户属于信任边界。

离线 `/docs` 为同源写请求自动补齐 `X-Workbench-Request`。Markdown 图片预览由前端读取当前资料的附件流，识别 PNG、JPEG、GIF 或 WebP 字节后生成页面内的临时对象 URL，离开预览时释放。附件原始下载继续走统一下载接口。

## 8. 备份、恢复与升级

备份是 ZIP64 容器，包含 `manifest.json`、`workbench.sqlite3` 和数据库引用的附件对象。清单包含 `format_version`、数据库 schema 版本、导出 SDK 版本、创建时间，以及每个数据库或附件成员的路径、字节数和 SHA-256。SQLite 快照保留工作台设置、业务 ID、记录版本、时间和关联。锁、临时文件及 SQLite WAL 文件均由每次打开重新管理。

### 备份流程

1. 获取工作台操作锁。通过 SQLite Online Backup API 写出一致的数据库快照，再从快照列举附件。持锁期间把这些不可变的对象复制到备份暂存目录并验证大小与摘要。
2. 校验数据库快照，生成带校验值的清单。在释放工作台锁后压缩暂存内容，压缩完成才发布本机目标文件或启动 HTTP 下载。对同名显式文件返回冲突，发布失败清理临时目录。
3. 客户端取消下载或工作进程中断时，清理临时备份。应用启动维护检查遗留临时文件，只清理能判定已经失效的文件。

### 恢复流程

1. 在指定的本机父目录下独占创建一个带 UUID 的新目录，登记为恢复中的工作台。常规打开入口拒绝使用任何未就绪的恢复目录。
2. 验证 ZIP 结构、清单版本、路径、条目唯一性和摘要。只接受清单列出的普通文件，限制条目数、压缩上传体积及实际解压字节数，拒绝绝对路径、越界路径、符号链接和损坏成员。临时空间不足会返回可诊断错误。
3. 校验 SQLite 完整性、外键和附件明细的一一对应关系。对可迁移的旧 schema 在恢复目录执行迁移并再次校验。更高的备份格式或 schema 返回兼容错误。
4. 为恢复出的工作台写入新的目录标识，沿用备份中记录的业务 ID。用同目录的原子替换发布完成标记并返回路径。中断、校验或迁移失败只影响新目录。清理失败时保留未就绪标记供之后清理。两份工作台独立演进，用户通过启动参数选择目录。

恢复默认限制为 4 GiB 压缩输入、8 GiB 解压内容和 100,000 个成员。备份使用相同默认上限，避免生成当前环境无法恢复的备份。压缩和解压使用有界流式 I/O，明确校验累积字节数。实现需要为备份和恢复保留压缩包及暂存目录所需的空间，并报告空间不足。

HTTP 在 multipart 解析过程中实施实际请求体上限，附件和恢复服务另行按文件字节数实施各自的上限。恢复先以只读模式验证 SQLite，关闭受信任 schema 和扩展加载，核对数据库结构符合所声明的已知版本后才运行应用内置迁移。已就绪的工作台目录须包含完整的版本标识和数据库，缺件时报告损坏。

## 9. 发行与兼容承诺

- 以 `pyproject.toml` 为 Python 构建入口，使用 `hatchling` 打包，声明 `personal-workbench` console script。wheel 为纯 Python 通用包，预编译的 Web 和文档资源列入包清单。sdist 同样携带构建好的静态文件，可由 Python 构建后端独立产出 wheel。
- 发行流水线先用锁定的前端依赖构建静态资源，再生成 wheel 和 sdist 并核对包内资源。从产出的真实 wheel 安装三平台矩阵，另从 sdist 构建并做一次干净安装验证。
- PyPI 和直接下载渠道交付同一个版本的 wheel，文件名与校验摘要保持一致。正式发布流水线通过人工触发、权限确认后发布，构建和安装验证可在未发布状态运行。
- HTTP 契约以 `/api/v1` 为兼容边界，Python 公开契约以 `personal_workbench` 的文档化入口为边界。新增可选字段属于兼容变化。已有字段、错误码和语义的破坏性变更进入新的 API 主版本。数据库 schema 和备份格式分别编号。

## 10. 实现顺序与验收

1. **存储与 Python SDK。** 建立数据目录、迁移、领域规则、类型化 DTO 和事务服务。用 Python 直接完成从项目创建到任务完成、资料归档、项目移除的完整流程。
2. **HTTP 与 CLI。** 接入 FastAPI、OpenAPI、启动命令与本机请求边界。对同一数据目录从 Python 写入、HTTP 读取，再从 HTTP 更新、Python 核对。
3. **Web 与附件。** 完成首页、独立任务、项目、知识库、搜索和设置。自动化浏览器验证记录创建、任务完成重开、归档恢复、上传下载、键盘操作和窄屏布局。
4. **备份恢复。** 验证从在线工作台生成可恢复的快照，原样恢复中文标题、带中文文件名的附件、所有项目与标签关系及 SHA-256。模拟上传提交前中断、数据库繁忙、磁盘不足、损坏备份和更新版本备份，核对可诊断错误及服务重启后的状态。
5. **打包与发布准备。** 在 Windows、Linux、macOS 的无 Node.js Python 环境安装真实 wheel，覆盖 Python 3.11 至 3.14。使用含空格和非 ASCII 字符的用户路径启动、写入、退出和重启。在 Windows 生成的备份恢复到 Linux 和 macOS，并至少从 macOS 或 Linux 反向恢复到 Windows。核对默认数据目录、端口冲突和离线加载文档与 Web 资源。

首版完成以真实发行包的安装与跨平台验收为准。草案中的应用名、前端依赖版本和默认参数在实现中落实，PyPI 包名与发布权限在发布前核验。
