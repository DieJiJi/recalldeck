# RecallDeck

RecallDeck 是一个面向本地学习的间隔重复卡片构建与复习工具。它支持从 Markdown 笔记导入知识条目、通过大模型生成带出处引用的草稿卡片、经人工审核后入库，并使用 FSRS（Free Spaced Repetition Scheduler）算法调度复习或导出为 Anki `.apkg` 牌组。

## 安装

要求 Python >= 3.10。

```bash
pip install -e .
```

如需运行测试：

```bash
pip install -e ".[dev]"
pytest
```

## 设计规矩

- **审核门槛**：AI 生成的卡一律 `draft`，人工审核通过（`approved`）才进复习队列和 `.apkg` 导出。
- **牌组主场**：一个牌组选一个主场（`home=self` 本地刷 / `home=anki` 导出刷），命令层有门禁防双调度分叉，`--force` 可越过并自担分叉。
- **调度**：FSRS（py-fsrs），状态存 SQLite；draft 卡不占到期队列，批准时才激活到期时间。

## 命令行用法

所有命令支持全局参数 `--db PATH`（默认 `recalldeck.db`）。

### 1. 导入 Markdown 笔记

```bash
recalldeck --db recalldeck.db import notes.md --deck "English Vocabulary" --home self --description "核心脉络"
```

- `--deck`：目标牌组名称（若已存在则复用）。
- `--home`：牌组归属，`self`（RecallDeck 本地复习）或 `anki`（以导出 Anki 为主），默认 `self`。
- `--description`：牌组说明，可选。

导入时按牌组内条目原文哈希自动去重（重复导入同一文件不产生重复条目），输出新增与跳过数量。

### 2. 生成待审核草稿卡片

```bash
recalldeck --db recalldeck.db cards generate --deck "English Vocabulary" --out review.md --limit 10
```

- 制卡模型二选一：OpenAI 兼容 API（环境变量 `RECALLDECK_API_BASE` / `RECALLDECK_API_KEY` / `RECALLDECK_MODEL`，DeepSeek/讯飞星火 MaaS/OpenAI/本地 Ollama 均可），或本地辅助脚本（`RECALLDECK_HELPER`，stdin 收 prompt、stdout 出 JSON `{content, usage}`）。
- 新生成的卡片默认状态为 `draft`（草稿），并写入指定的 Markdown 审核文件 `review.md`。
- 输出生成数量、入库数量、校验错误及 Token 用量（若有）。

### 3. 人工审核并批准卡片

编辑 `review.md`，将要通过的卡片前的 `- [ ] 通过` 改为 `- [x] 通过`，必要时可直接修改 `正面：` 与 `背面：` 的内容，然后执行：

```bash
recalldeck --db recalldeck.db cards approve review.md
```

- 勾选 `[x]` / `[X]` 的卡片会更新文本并将状态改为 `approved`。
- 勾选 `- [x] 拒绝` 的卡片状态改为 `rejected`；都不勾保持 `draft`。审核文件附每条原文全文，方便对照核对问答是否忠实。
- 制卡按每批 5 条分批调用模型，单批失败不影响其他批次；出处须为原文子串且不少于 8 个内容字符，否则拒卡并报错。

### 4. 本地复习（FSRS 调度）

```bash
recalldeck --db recalldeck.db review --deck "English Vocabulary" --limit 20
```

仅抽取状态为 `approved` 且已到期（`due_at <= now` 或为空）的卡片。
复习交互流程：
- 显示正面后按回车揭示背面；
- 输入评分：`1`（Again / 重来）、`2`（Hard / 困难）、`3`（Good / 良好）、`4`（Easy / 简单）；
- 输入 `s` 跳过，`q` 退出。

### 5. 导出 Anki 牌组（.apkg）

```bash
recalldeck --db recalldeck.db export --deck "English Vocabulary" output.apkg
```

仅导出 `approved` 状态的卡片。若牌组下没有已批准卡片，命令会返回错误。

### 6. 查看统计信息

```bash
recalldeck --db recalldeck.db stats
recalldeck --db recalldeck.db stats --deck "English Vocabulary"
```

## 设计说明

1. **草稿审核门禁（Draft Review Gate）**
   大模型生成的卡片必须经过严格的结构与出处校验（`source_excerpt` 必须为原文子串），并且以 `draft` 状态入库。只有通过人工在 Markdown 审核文件中勾选确认后，才会变为 `approved` 状态，参与本地复习或 Anki 导出。
2. **牌组归属（Deck Home: `self` / `anki`）**
   每个牌组支持标记 `home` 属性为 `self`（默认在 RecallDeck 内用 FSRS 复习）或 `anki`（主要作为 Anki 牌组生产与导出工具），方便管理不同学习工作流。
3. **FSRS 调度**
   基于 `py-fsrs`（`fsrs >= 6, < 7`）封装确定性调度器（`enable_fuzzing=False`），以 JSON 格式保存每次复习前后的卡片状态快照，并记录完整 `review_logs`。
4. **Anki 导出**
   基于 `genanki` 生成 `.apkg` 文件。模板使用固定 `model_id`，牌组 `deck_id` 由牌组名称的 SHA-256 哈希稳定推导，确保多次导出可覆盖更新；导出前对字段执行 HTML 转义并将换行转换为 `<br>`。

## 许可证

MIT License. Copyright (c) 2026 DieJiJi.
