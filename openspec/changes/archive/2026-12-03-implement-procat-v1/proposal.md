## Why

ProCat 已有功能设计和可点击原型，用户需要一个可安装、可持久化的本机工具，让 Web 界面、Python 脚本和 HTTP 客户端都能管理同一个工作台。

## What Changes

- 交付 `personal-workbench` Python 包和命令行。首次启动自动初始化 SQLite，Web 和 API 文档离线可用。
- 实现项目、独立任务、项目任务、完成与归档，以及笔记、书签、标签、附件和全局搜索。
- 按 ProCat 原型交付中文 Web 界面，包含首页月历、独立任务、项目、知识库、归档、搜索和设置。
- 交付 ZIP 备份与恢复，支持在 Windows、Linux 和 macOS 间迁移到新目录。
- 构建 wheel 和 sdist，准备并验证 PyPI 安装流程。正式发布沿用设计中的人工触发流程。

## Capabilities

### New Capabilities

- `workspace-delivery`：本机数据目录、SQLite 持久化、客户端契约、启动与发行。
- `task-project-management`：任务状态、日期筛选、项目生命周期和归档规则。
- `knowledge-library`：笔记、书签、标签、附件和全局搜索。
- `workbench-web`：ProCat 页面、历史导航、编辑反馈和响应式交互。
- `backup-restore`：一致性备份、格式校验和独立目录恢复。

### Modified Capabilities

## Impact

- 新增 `personal_workbench` Python 包、`personal-workbench` 命令和 `/api/v1` HTTP 接口。
- 引入 FastAPI、Uvicorn 和 SQLite 数据层，使用 Preact、TypeScript 和 Vite 构建随包分发的 Web 静态资源。
- 首版面向本机单用户。远程自托管、多人协作、子任务、看板、重复任务、提醒、网页正文抓取、自定义字段和记录批量导入留作后续版本。
- [SDK 设计](../../../docs/2026-12-02/DESIGN.md) · [前端设计](../../../docs/2026-12-02/frontend/DESIGN.md) · [交互原型](../../../docs/2026-12-02/frontend/prototype.html)
