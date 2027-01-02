# 迁移计划：指令预算 oracle（2027-01-02）

数据集已推送：`program-reduction-dataset` `d816e6c`（35/35 entries）。
验证：35×35 矩阵 35/35 diagonal preserved、1190/1190 off-diagonal rejected、0 timeout（见 `INSTRUCTION_BUDGET_REPORT.md`）。
截至 2027-01-02 18:49，实验活跃任务为 0；scheduler PID 206598 已暂停启动（不再启动新任务），仍在运行等待。

## 原则

- 本次只替换**保护机制**（wall-clock timeout → 固定 CPU 指令预算），bug 判定语义不变；因此旧缓存 verdict 仍有效。
- 不删除旧缓存行、不改历史 run 结果、不修改正在进行的实验目录。
- 运行副本在 `~/Data/program-reduction-paper-data`（非 git）；源码在 `~/Code/program-reduction-experiments`。改完源码后同步到 Data 副本，再重启。

## 1. 清场与备份

1. 确认活跃 cgroup 任务为 0，scheduler 无启动动作。
2. 确认没有 cache server / adapter 进程写 DB。
3. 备份缓存 DB（约 4.2 GB）：
   - `sqlite3 cache_pilot/oracle_cache_v2.sqlite ".backup cache_pilot/oracle_cache_v2.sqlite.pre_insguard_20270102.bak"`
   - 校验备份 `PRAGMA integrity_check` 与行数。
4. 清理只在主机侧生成的 serial 副本目录 `/tmp/predict_serial_entries`（不碰数据集与 run 目录）。

## 2. 修复 serial oracle 入口（必须先做）

当前 `tools/cache_proxy/serial_predict.py` 对 5 条新脚本的旧变换已不再匹配（`StopIteration`）：
`checkerframework-6430`、`checkerframework-6566`、`ecj-177`、`ecj-5567`、`javac-8280873`。

- 这 5 条现在已由自身事件/预算逻辑保证顺序与确定性；在 `serialize_oracle()` 中对这 5 个 `entry_id` 直接返回原 `oracle`（不再套旧的 Python/shell 变换）。
- 其它 30 条保持现有 `serialize_oracle` 逻辑。
- 验证：
  1. 对全部 35 条运行 `make_serial_entry`，确认全部成功；
  2. 在 scratch 中生成 serial 副本，用单 CPU、`--security-opt seccomp=unconfined` 跑 35 个种子，要求 35/35 exit 0；
  3. 至少对 5 条修改条目抽测非对角候选，确认仍被拒。
- 把修改后的 `serial_predict.py` 同步到 `~/Data/program-reduction-paper-data/tools/cache_proxy/`（runtime 副本），并在 experiments 源码仓提交。

## 3. 缓存 re-key（保留 verdict，不重算）

缓存 key 公式（`server.py`）：
`sha256('\0'.join([SCHEMA_VERSION, entry_id, oracle_sha256, predict_sha256, image_id, targets_hash, candidate_sha256, kind]))`，表 `verdict_cache_v2`，schema `v2`。

本次 `oracle.canonical_sha256` 按既有惯例保留 legacy 值，**未变**；变化的是 `predict_sha256`（35 条所有新 `predict.sh` 哈希均变；serial 副本哈希也随 serial_predict 变化）。`image_id`、`targets_hash`、`candidate_sha256`、`kind` 不变。

1. 先做只读盘点：
   - `SELECT entry_id, oracle_sha256, predict_sha256, COUNT(*) FROM verdict_cache_v2 GROUP BY 1,2,3;`
   - 记录每个 entry 的待映射组和目标组行数。
2. 构建映射 `old_predict_sha -> new_predict_sha`：
   - parallel：旧 `git show 1d79e95:datasets/.../predict.sh` 的 sha → 新 `d816e6c` 对应文件 sha；
   - serial：按旧 `serial_predict` 语义重建旧 serial 文本的 sha（能重建则纳入映射），新 serial 文本按修复后的 `serial_predict` 生成；
   - 只映射 `oracle_sha256` 等于当前 entry canonical（legacy）的组；未知历史组不映射。
3. 在单事务中对该映射组做 rekey：
   - 用行内现有字段按上述公式计算新 `cache_key`；
   - `UPDATE verdict_cache_v2 SET cache_key=?, predict_sha256=? WHERE cache_key=?`；
   - 保留 `verdict`、`oracle_exit_code`、`oracle_miss_wall_ns`、`created_at`、`entry_dir`；
   - 若主键冲突，先中止并报告，不覆盖任何行。
4. 校验：
   - 总行数不变；每个已映射 entry 行数不变；无重复 key；
   - 用新 key 公式对原 key 集合逐行重算，0 漏映射；
   - 抽样用 `server.py` 的 lookup 路径或实际 warm 运行验证命中原 verdict；
   - 未映射组保留原样（下次运行将 miss 并重算，不丢数据）。

## 4. 重启与观察

1. 清空 `/tmp/predict_serial_entries` 中旧副本。
2. 启动：`ADOPT_ACTIVE=1 bash replication_tasks/start_adaptive_cached.sh`（当前无活跃任务）。
3. 观察 scheduler 日志与 `cache_events.jsonl`：首轮 cache hit 应回升；检查无 `StopIteration`、无 `125` 基础设施失败。
4. `checkerframework-1838`、`rust-162109` 保持 `excluded_entries.txt` 暂停，除非另行批准恢复。

## 回滚

- 停 scheduler 后恢复备份 DB：`cp .bak` 或 `sqlite3 .restore`；
- 数据集回退 `git revert d816e6c`（或 checkout 1d79e95 后重新生成 serial 副本）；
- 不删除任何 replication run 目录与历史缓存备份。
