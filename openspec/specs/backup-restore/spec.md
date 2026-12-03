# backup-restore Specification

## Purpose

让用户通过 Python SDK、CLI 或 Web 携带完整工作台数据，在本机或另一操作系统恢复到一个新目录，并能识别无效或不兼容的备份。

## Requirements

### Requirement: ZIP 一致性备份

系统 SHALL 通过 `Workbench.backup()`、`personal-workbench backup` 和 `POST /api/v1/backups` 生成 ZIP64 备份。ZIP SHALL 包含 `manifest.json`、一致的 SQLite 快照和快照所引用的全部附件，保留记录 ID、内容、关联、版本与配置。清单 SHALL 包含格式和数据库版本、导出 SDK 版本、时间，以及数据库及附件成员的路径、大小和 SHA-256。目标同名文件 SHALL 返回冲突，附件缺失或损坏 SHALL 使备份失败并报告关联 ID。

#### Scenario: 同时编辑时仍可恢复备份
- **WHEN** 用户在工作台可用时请求备份，另一客户端同时写入记录
- **THEN** 备份是可恢复的单一数据快照，数据库中的每条附件引用都对应 ZIP 中可校验的对象

### Requirement: 新目录恢复与失败隔离

系统 SHALL 通过 `Workbench.restore()`、`personal-workbench restore --into` 和 `POST /api/v1/restores` 恢复备份。在指定父目录或 HTTP 选择的同级 `personal-workbench-restores` 下 SHALL 创建带新工作台标识的目录，业务记录 ID 继续有效。只有 ZIP、SQLite 结构及完整性、外键、附件校验和所需数据库迁移均成功时，系统才 SHALL 标记新目录可用。任何失败 SHALL 保持已有工作台可用，未就绪的恢复目录不得被当作正常工作台打开。

#### Scenario: 跨平台恢复中文记录和附件
- **WHEN** 用户将一平台生成的有效备份恢复到另一支持平台
- **THEN** 新目录包含相同记录、时区、版本、标签、项目关联及原始附件字节，可通过指定数据目录启动

#### Scenario: 恢复中断
- **WHEN** 在发布就绪标记前恢复被中断
- **THEN** 原工作台仍可使用，新目录在清理前无法作为常规工作台打开

### Requirement: 备份兼容性与体积限制

系统 SHALL 使用有界流式 I/O，默认限制 4 GiB 压缩输入、8 GiB 实际解压字节和 100,000 个 ZIP 成员，并用相同上限约束备份输出。恢复 SHALL 拒绝重复或越界路径、绝对路径、符号链接、未列出的文件、无效摘要以及 SQLite 或附件不一致的数据。支持的旧版本 SHALL 在目标目录迁移，较新格式或数据库版本 SHALL 返回兼容错误。HTTP 上传 SHALL 限制实际请求体，服务 SHALL 独立校验文件字节数。

#### Scenario: 损坏或超限的 ZIP
- **WHEN** 备份文件成员摘要错误、结构无效或实际内容超过适用上限
- **THEN** 返回可诊断的格式或大小错误，系统不发布可启动的恢复目录
