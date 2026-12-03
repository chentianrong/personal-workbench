# 周回顾

## 1. 生成正文

`SCRIPT` 是脚本绝对路径。`URL` 和 `DATA_DIR` 使用 `status` 返回值。

当前周用以下命令。

```text
python "SCRIPT" --url "URL" --data-dir "DATA_DIR" weekly
```

指定某一周时，用 `--week` 传入那一周里的任意日期，格式为 `YYYY-MM-DD`。下面的例子生成 2026-11-30 至 2026-12-06 的回顾。

```text
python "SCRIPT" --url "URL" --data-dir "DATA_DIR" weekly --week 2026-12-02
```

## 2. 核对三组任务

- **进行中**是当前状态为进行中的任务。
- **已逾期**是截止日早于工作台今天、仍未完成的任务。同一条任务可能同时出现在前两组。
- **本周完成**按工作台时区，统计从周一到周日完成的任务，包含归档项目中的完成记录。

## 3. 展示或保存

在聊天中展示返回的 `body`。例如：

> **ProCat 周回顾｜2026-11-30 至 2026-12-06**
>
> **进行中**
>
> - 核对目录（截止 2026-12-04）
>
> **已逾期**
>
> 无
>
> **本周完成**
>
> - 整理需求清单（完成 2026-12-02）

用户要求保存为 ProCat 笔记时，使用 `--save`。同时需要指定周时，沿用 `--week`。保存后返回 `note.id`。

```text
python "SCRIPT" --url "URL" --data-dir "DATA_DIR" weekly --week 2026-12-02 --save
```

## 时区数据缺失

遇到 `timezone_data_missing` 时，用运行客户端的同一 Python 安装 `tzdata`，再重试。

```text
python -m pip install tzdata
```
