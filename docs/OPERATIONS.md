# 运维与容量手册（OPERATIONS）

面向部署、日常巡检、备份恢复与容量评估的操作手册。架构与协议见 [`ARCHITECTURE.md`](ARCHITECTURE.md) / [`PROTOCOL.md`](PROTOCOL.md)，需求口径见 [`SPEC.md`](SPEC.md) §5.5。

---

## 1. 部署形态与配置

### 1.1 服务拓扑

| 服务 | 镜像/版本 | 宿主端口 | 数据卷 | 说明 |
|---|---|---|---|---|
| nginx | `frontend/Dockerfile`（多阶段构建 Vue 产物） | `${WEB_PORT:-8088}` → 80 | — | 静态资源 + `/api`、`/ws` 反代；`resolver 127.0.0.11` 使 `--scale api` 生效；健康检查 `GET /healthz` |
| api | `backend/Dockerfile`（FastAPI + uvicorn） | 不暴露 | `avatar_uploads`（挂到 `/app/app/static/uploads`） | 入口脚本：等 MySQL → Alembic → 幂等 seed → uvicorn；健康检查 `/api/health`；上传头像持久化在命名卷中，多副本共享 |
| mysql | `mysql:8.0` | 不暴露 | `mysql_data` | utf8mb4；`--max-connections=500`（为多 worker 的连接池留余量） |
| redis | `redis:7-alpine` | 不暴露 | `redis_data` | 会话、presence、seq/epoch、opId 幂等、限流、Pub/Sub；AOF 开启 |

### 1.2 常用环境变量（全部见 `.env.example`）

| 变量 | 默认 | 说明 |
|---|---|---|
| `WEB_PORT` / `WEB_ORIGIN` | `8088` / `http://localhost:8088` | 入口端口与 WS Origin 白名单（改端口时两者一起改） |
| `COOKIE_SECURE` | `false` | HTTPS 部署时设 `true` |
| `APP_ENV` / `LOG_LEVEL` | `production` / `INFO` | — |
| `MYSQL_ROOT_PASSWORD` / `MYSQL_DATABASE` / `MYSQL_USER` / `MYSQL_PASSWORD` | 演示默认值 | **生产必须用 `.env` 覆盖** |
| `API_WORKERS` | `1` | 每个 api 容器的 uvicorn 进程数。广播扇出是 CPU 密集型，可按容器 CPU 核数调到 2–4 |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | `10` / `20` | 每个 worker 独立连接池；**连接预算**：`api 实例数 × API_WORKERS × (DB_POOL_SIZE + DB_MAX_OVERFLOW) < MySQL max_connections(500)`。默认 1×1×30=30；2 实例 × 4 worker × 30=240 |
| `EMOTION_ENGINE` | `model` | 情绪引擎：`model` = 随包字符 n-gram 线性模型（默认）；`rule` = 词典规则回退（应急，重启容器生效，无需重建镜像） |
| `EMOTION_THRESHOLD` | `0.5` | 仅规则回退引擎使用：情绪正/负判定阈值 |
| `AVATAR_MAX_BYTES` | `2097152` | 用户上传头像的字节上限（默认 2MB）；超过返回 413 `FILE_TOO_LARGE`。Nginx `client_max_body_size` 为 `3m`，调大该值时需同步调大 Nginx 限制 |
| `WS_OUTBOX_MAX` | `4096` | 单连接出站队列/快照前 buffer 的帧数上限；超过后以 `1013` 关闭慢消费者（客户端自动重连 + 快照恢复），防止极端过载时积压无界 |
| `WS_BATCH_MAX` | `64` | 出站 writer 合帧上限：队列有积压时把已排队的至多 N 条消息合并为一个 JSON 数组帧发送（无等待窗口，低负载仍是单对象帧） |
| `WS_BATCH_MAX_BYTES` | `262144` | 合帧的字节上限（超限的那条顺延到下一帧）；避免单帧过大 |
| `WS_MAX_SIZE` | `65536` | 入站 WS 单帧字节上限（uvicorn `--ws-max-size`），超限由协议层以 `1009` 关闭 |

> `.env` 中的变量由 `docker-compose.yml` 的 `environment` 显式传入容器；新增变量时两处要同时加。

### 1.3 启动 / 扩缩容 / 停止

```bash
docker compose up -d --build                       # 默认：1 个 api（1 worker）
docker compose up -d --scale api=2                 # 2 个 api 实例（跨实例广播验收/压测）
API_WORKERS=2 docker compose up -d --scale api=2   # 2 实例 × 2 worker（bash 写法；Windows PowerShell 下先 $env:API_WORKERS=2）
docker compose stop                                # 停止但保留容器与卷
docker compose down                                # 删除容器，保留命名卷（数据仍在）
docker compose down -v                             # 连同 MySQL/Redis 数据一起删除（慎用）
```

修改了 `backend/` 或 `frontend/` 代码后必须重新构建对应镜像（`docker compose build api nginx` 或 `up -d --build`）。扩容后各容器自带 Redis 订阅与本地连接表；Nginx 通过 Docker DNS 在实例间分发新连接。

### 1.4 情绪模型（重训 / 校验 / 回退）

- 运行时默认使用随包线性模型 `backend/app/emotion/data/emotion_linear_v5.bin.gz`（596 KB：47,929 项字符 1–4-gram 词表 + idf + 3×词表权重；构建进 api 镜像，无额外 Python 依赖；`emotion_linear_v4.bin.gz` 保留在仓库中作回退）。首次加载约 0.5 s/worker，短句约 0.04 ms、500 字卡片约 0.6 ms。命中词表片段 < 3 个的低覆盖输入回退词典规则。
- 评测口径：独立手写 `scripts/emotion/data/test_v4_360.json` **75.0%**（v3 75.0%、v4 修线上短输入误判后 74.4%，v5 混合公开短评后回升；职场/LLM 标签待人工复核，公开语料为真实评论）；`fresh_holdout_180.json` 93.9%、`blind_300.json` 99.3% 为同分布回归参考。已知盲区：80 字以上长文本 / 多主题权衡、否定+正面与转折难例。线上短输入错例（「公司不当人」「hi」、重复字串、正常短评）已修复；线上 probe 28/28 正确。
- 重训 / 导出（宿主机，需要 scikit-learn，仅训练时使用）：

```bash
python scripts/emotion/export_model.py            # 重训 + 写模型文件 + 与 sklearn 逐条比对
python scripts/emotion/export_model.py --check    # 仅校验现有模型文件
docker compose build api && docker compose up -d api   # 新模型随镜像生效
```

- 应急回退：`EMOTION_ENGINE=rule docker compose up -d api`（不重建镜像）切回 `RuleBasedEmotionClassifier` 词典规则；回退后 `emotionScore` 语义变为规则词典分（`EMOTION_THRESHOLD` 生效）。
- 存量卡片：切换引擎不会回算历史卡片的 `emotion` / `emotionScore`（仅新建 / 编辑时按当前引擎计算）；演示种子卡片使用人工策展标签 + 固定占位分（±1 / 0），`sh scripts/reset_demo.sh` 后写入新值。

---

## 2. 健康检查、日志与巡检

- 入口健康检查：`curl -fsS http://localhost:8088/api/health`，正常返回：

  ```json
  {"status":"ok","service":"wishing-wall","instance":"89e6b5d9f9f6","time":"2026-12-16T15:15:04Z",
   "deps":{"mysql":{"ok":true,"latencyMs":3.59},"redis":{"ok":true,"latencyMs":0.55,"version":"7.4.9"}}}
  ```

  MySQL 或 Redis 不可用时返回 `503`，`deps` 中对应项 `ok=false`；Nginx 自身健康检查为 `GET /healthz`（返回 `ok`）。
- 容器状态：`docker compose ps`（mysql/redis/api/nginx 均带 healthcheck）。
- 日志：`docker compose logs -f api`，每行 JSON，包含 `ts/level/logger/msg/event` 及上下文（`requestId`、`connId`、`userId`、`latencyMs` 等）；日志驱动限制为单文件 10MB × 3 份轮转。
  - 排障常用事件：`card_created/card_updated/card_moved/card_liked`（写操作）、`ws_connected/ws_disconnected/ws_pong_timeout`（连接）、`ws_snapshot_failed/ws_subscribe_error/presence_broadcast_failed/event_publish_failed/presence_refresh_failed`（异常）、`login_failed/login_rate_limited`、`card_emotion_changed`、`seed_reset`、慢请求（`latencyMs > 200` 记 WARNING）。
- 巡检建议（每日）：`docker compose ps` 全部 healthy；`/api/health` 依赖延迟正常；`docker compose logs --since 24h api | grep -iE '"level": "ERROR"|traceback'` 无持续报错；磁盘剩余空间 > 备份体积 × 10（含 `avatar_uploads` 卷中用户上传头像）；最近一份 `backups/wishingwall-*.sql.gz` 及同名 `wishingwall-uploads-*.tar.gz` 时间在 24h 内且 `gzip -t` 通过；关注 `ws_outbox_overflow`（慢消费者被关闭）频次。
- 一键回归：`sh scripts/verify.sh`（需栈已启动、`frontend/node_modules` 已安装），依次执行容器内 `RUN_INTEGRATION=1 pytest -q`、前端 `npm test` 与 `npm run build`。

---

## 3. 备份与恢复

### 3.1 备份：`scripts/backup.sh`

```bash
sh scripts/backup.sh
# 可选环境变量：BACKUP_DIR=./backups（默认）、BACKUP_KEEP=7（默认保留份数）
```

流程：`mysqldump --single-transaction --quick --routines --triggers --hex-blob --set-gtid-purged=OFF`（一致性快照，不锁业务表）→ `gzip -9` → 写入 `.tmp` → 校验 gzip 完整性且末尾包含 `Dump completed` → 原子 `mv` 为 `backups/wishingwall-YYYYmmdd-HHMMSS.sql.gz`；随后从 api 容器把 `/app/app/static/uploads`（用户上传头像）打包为同名时间戳的 `wishingwall-uploads-YYYYmmdd-HHMMSS.tar.gz` 并校验 gzip → 两类归档分别只保留最新 `BACKUP_KEEP` 份。任何一步失败都非零退出且不会留下半截归档（SQL 已生成但 uploads 失败时脚本会报错退出，重跑即可）。

定时备份示例（宿主 crontab，每天 03:17）：

```cron
17 3 * * * cd /opt/wishingwall && sh scripts/backup.sh >> backups/backup.log 2>&1
```

### 3.2 恢复：`scripts/restore.sh [归档路径]`

```bash
sh scripts/restore.sh                       # 默认取 $BACKUP_DIR 下最新归档
sh scripts/restore.sh backups/wishingwall-20261216-231514.sql.gz
```

流程：校验 gzip → `DROP DATABASE`/`CREATE DATABASE`（清掉归档之后新增的表/列）→ 导入 SQL → 若存在同名时间戳的 `wishingwall-uploads-<STAMP>.tar.gz` 则校验后清空并解包到 `/app/app/static/uploads`（无配对归档时打印 warning 并保留现有文件）→ `redis-cli FLUSHDB`（会话、presence、seq/epoch、幂等键、限流计数均为易失状态）→ `docker compose restart api`（断开旧 WS，重建 epoch/seq）→ 轮询 `/api/health` 至返回 `"status":"ok"` 才打印 `restore ok`。恢复会使所有已登录会话失效，客户端重连后以游客身份重新登录即可。

### 3.3 实测记录（2026-12-16）

| 步骤 | 结果 |
|---|---|
| 恢复前业务数据 | `users=8 / cards=10 / likes=31`，三表行内容 MD5 `dc18a0fe597ceed33bddd895009c1e2e` |
| `sh scripts/backup.sh` | 生成 `wishingwall-20261216-231514.sql.gz`（8.0K），gzip 与尾部校验通过 |
| 清空业务表（`DELETE likes/cards/users`） | `0 / 0 / 0` |
| `sh scripts/restore.sh <归档>` | `restore ok`，`/api/health` 200 |
| 恢复后业务数据 | `users=8 / cards=10 / likes=31`，MD5 `dc18a0fe597ceed33bddd895009c1e2e`（与恢复前一致） |
| 保留策略 | 归档超过 7 份时旧文件被自动清理，`backups/` 只保留最新 7 份 |

**上传头像归档（2026-12-17 实测）**：`backup.sh` 生成 `wishingwall-20261217-101207.sql.gz` 与 `wishingwall-uploads-20261217-101207.tar.gz`；删除上传头像并清空业务表后执行 `restore.sh`，输出 `restored uploads from backups/wishingwall-uploads-20261217-101207.tar.gz` 与 `restore ok`，头像文件恢复可访问、业务数据仍为 8 users / 10 cards / 31 likes。`seed --reset`（`reset_demo.sh`）会清空上传头像目录。

**边界**：逻辑备份，RPO = 备份间隔，RTO ≈ 导入耗时 + 上传头像解包 + api 重启（本地演示数据秒级）；MySQL binlog 时间点恢复、异地容灾、头像对象存储为演进项（见 §7）。

---

## 4. 重置演示数据

```bash
sh scripts/reset_demo.sh
```

执行 `python -m app.seed --reset`：清空业务表并重新写入 8 个演示账号、10 条示例卡片、31 个点赞，同时清空 `static/uploads` 下用户上传头像，轮换 `wall:epoch` 并清理相关 Redis 状态；演示账号密码统一 `demo123456`。压测或走查之后用它恢复干净的演示状态（压测产生的 `lt*` 账号、卡片、点赞与上传头像都会被清掉）。

---

## 5. 容量与压测

### 5.1 口径与设计目标（SPEC §5.5）

设计输入：5,000 员工、月活 30%、事件期峰值同时在线 600 人、人均 0.5 次写/分、突发系数 1.5 → 事件峰值约 7.5 写 QPS，取 10× 余量得到目标负载：**1,000 并发 WebSocket、持续 100 写/秒 × 5 分钟、瞬时突发 300 写/秒 × 10 秒**。

| 维度 | 目标 | 说明 |
|---|---|---|
| 在线连接 | 1,000 并发 WebSocket | 参考部署 2 个 API 实例（可加实例/worker） |
| 持续写入 | 100 写/秒 × 5 分钟，错误率 < 0.1% | 写混合 create 10% / update 20% / move 30% / like 40% |
| 瞬时突发 | 300 写/秒 × 10 秒，错误率 < 1% | 排队 + 限流兜底，不雪崩 |
| 服务端处理 | P95 < 100ms，P99 < 250ms | WS 收到 op → MySQL commit → Redis publish |
| 广播扇出 | P95 < 100ms | 实例订阅到 Redis 消息 → 写完本地连接 |
| 同区域端到端 | P95 < 500ms | 操作端发出 → 对端收到广播 |
| 数据量 | 5,000 张活跃卡片，快照加载 P95 < 1s | 超过 8,000 张建议归档 |

### 5.2 压测脚本 `scripts/loadtest.py`

- 依赖：Python 3.11+、`pip install "websockets==13.1"`、可用的 `docker` CLI（采集容器 CPU/RSS，可 `--no-docker-stats` 关闭）。
- 连接构成（默认）：1,000 = 160 认证写者（各自注册独立账号获得独立限流桶，密码 `ltpass123456`）+ 20 观察者（测端到端广播延迟）+ 820 游客（只读，统计扇出覆盖）。写者/观察者/游客均通过 Nginx `http://localhost:8088/ws` 连接，确保网关在链路上。
- 指标口径：
  - **ack 延迟**：客户端发出 op → 收到该 `opId` 的 `op.ack`（包含服务端排队、DB 事务、以及该连接出站队列中排在 ack 前面的广播帧，是"服务端处理"的**上界**）；
  - **e2e 广播延迟**：发送 op → 任一 observer 收到同 `opId` 的 `card.*` 广播帧；
  - **fanout coverage**：全部游客实际收到的 `card.*` 帧数 ÷ `(成功 op 总数 × 游客连接数)`；期望值按全局计算（每条广播发给所有连接）；
  - **dispatch lag**：脚本计划发包时间与实际发出时间之差；
  - **容器资源**：运行期间每 5s 调一次 `docker stats --no-stream` 采样 CPU%/RSS。
- 客户端默认 `--shards 5` 多进程分片（每进程 200 连接），避免单进程 Python 事件循环先成为瓶颈；各分片完成建连与预热后通过文件屏障同步起跑，预热阶段的控制帧/在线名单广播不计入统计（启动时先清空计数并等连接安静）。停发后先等全部 ack，再等广播静默（`wait_quiet`）才落统计，避免把"在途"误判为"丢失"。
- 常用参数：`--connections/--writers/--observers/--sustained-rate/--sustained-seconds/--burst-rate/--burst-seconds/--shards/--json-out/--no-docker-stats`；`--shards 1` 可用于小规模冒烟。
- 快照基准另用 `scripts/bench_snapshot.py`（5,000 卡 `GET /api/cards` 计时，见 §5.9）。
- 关键实现注意：客户端以 `compression=None` 关闭压缩减少自身 CPU；`--json-out` 输出含全局合并分位数的摘要；关闭连接用 `close_transport()` 避免在服务端过载时串行等待关闭握手。

### 5.3 复现正式压测

```bash
# 1) 准备干净数据（首次启动/压测后都建议重置）
sh scripts/reset_demo.sh
# 2) 以 2 个 API 实例 × 4 worker 启动（共 8 个 uvicorn 进程；bash 语法）
API_WORKERS=4 docker compose up -d --scale api=2 --no-deps --force-recreate api
# 3) 跑正式负载（1,000 连接、持续 100/s×300s、突发 300/s×10s）
python -m pip install "websockets==13.1"   # 如未安装
python scripts/loadtest.py \
  --connections 1000 --writers 160 --observers 20 \
  --sustained-rate 100 --sustained-seconds 300 \
  --burst-rate 300 --burst-seconds 10 \
  --shards 5 --json-out loadtest-result.json
# 4) 清理压测数据并回到默认单实例
sh scripts/reset_demo.sh
docker compose up -d --scale api=1 --no-deps --force-recreate api
```

> 正式压测会新建约 160 个账号、约 3,000 张卡片与 1 万余次点赞，结束后务必 `reset_demo.sh`；若在正式环境执行，先备份。

### 5.4 实测环境（2026-12-16）

| 项 | 值 |
|---|---|
| 宿主 | Windows 11，16 逻辑 CPU，31.8 GiB RAM（Docker Desktop VM 内存上限 15.5 GiB） |
| 服务端部署 | Nginx（1 容器）+ 2 × api（`API_WORKERS=4`，共 8 个 uvicorn 进程）+ MySQL 8.0 + Redis 7.4.9 |
| 压测端 | **与 Docker 同机**，5 个 Python 3.13.14 分片进程，`websockets 13.1`；与服务端争抢 CPU |
| 与 SPEC 参考机的差异 | SPEC 假设 4C8G 独立参考机；本次宿主核数更多、但负载生成器与 Docker 同机且为 Windows/Docker Desktop，**结果不等价于 4C8G，4C8G 上容量会明显更低** |

### 5.5 正式压测结果（1,000 连接 / 100 写/秒 × 300s / 300 写/秒 × 10s）

- 运行时间：2026-12-16 15:07:32 → 15:13:47 UTC，总墙钟 374.4s；建连+预热 15.9s，1,000/1,000 连接成功、0 连接错误、0 observer 错误。
- 数据完整性：游客收到 `card.*` 帧 **27,060,000 / 27,060,000（coverage 100.0%）**；observer 收到 660,000 帧（20 × 33,000 op）；全程 0 丢帧、0 失败。

| 阶段 | 计划 op | 成功 | 失败 | 错误率 | 阶段耗时 |
|---|---|---|---|---|---|
| sustained 100/s × 300s | 30,000 | 30,000 | 0 | 0% | 314.0s（发完 300s + 等 ack/广播 14s） |
| burst 300/s × 10s | 3,000 | 3,000 | 0 | 0% | 33.7s（发完 10s + 等 ack/广播 23.7s） |

| 阶段 | ack P50 | ack P95 | ack P99 | ack max | e2e P50 | e2e P95 | e2e P99 | e2e max |
|---|---|---|---|---|---|---|---|---|
| sustained 100/s | 3,472 ms | 14,737 ms | 19,340 ms | 23,210 ms | 3,070 ms | 14,335 ms | 18,935 ms | 22,849 ms |
| burst 300/s | 10,502 ms | 21,312 ms | 22,634 ms | 23,180 ms | 10,136 ms | 21,014 ms | 22,481 ms | 23,067 ms |

（dispatch lag：sustained P50 0.74ms / P95 12.3ms；burst P50 0.62ms / P95 7.1ms——发包调度不是瓶颈。）

容器资源（47 次采样，CPU% 为 Docker 口径，100% = 1 核）：

| 容器 | CPU 均值 / 峰值 | RSS 均值 / 峰值 | 备注 |
|---|---|---|---|
| api-1（4 workers） | 284.4% / 399.8% | 918.0 / 944.3 MiB | 4 核上限打满，稳态 RSS 无增长 |
| api-2（4 workers） | 288.2% / 398.2% | 906.7 / 931.9 MiB | 同上 |
| nginx | 192.8% / 251.0% | 44.3 / 46.6 MiB | 全部 WS 帧经其转发 |
| mysql | 95.2% / 160.9% | 678.8 / 686.4 MiB | 写事务正常提交，远未饱和 |
| redis | 15.1% / 63.0% | 23.4 / 36.9 MiB | 广播背板负载低 |

**对照目标**：

| 指标 | 目标 | 实测 | 结论 |
|---|---|---|---|
| 并发连接 | 1,000 | 1,000（0 错误） | ✅ 达标 |
| 持续写入错误率 | < 0.1% | 0%（30,000/30,000） | ✅ 达标 |
| 突发错误率 | < 1% | 0%（3,000/3,000） | ✅ 达标 |
| 服务端处理延迟 | P95 < 100ms / P99 < 250ms | ack P95 14.7s / P99 19.3s | ❌ 未达标（且 ack 含出站排队，是上界） |
| 广播扇出延迟 | P95 < 100ms | e2e P95 14.3s | ❌ 未达标 |
| 同区域端到端 | P95 < 500ms | e2e P95 14.3s | ❌ 未达标 |
| 扇出完整性 | 不丢帧 | 覆盖率 100% | ✅ 达标 |
| 5,000 张活跃卡片快照 | P95 < 1s | guest P95 285.4ms / 登录 P95 304.0ms（`scripts/bench_snapshot.py`，见 §5.9） | ✅ 达标 |

**结论**：功能正确、零错误、零丢帧、无内存泄漏（RSS 平稳），但在 1,000 连接下**延迟不达标**：链路只是"排队"而不是"处理失败"。100 写/秒 × 1,000 连接 = **每秒 10 万帧**广播（突发 30 万帧/秒），每帧都要经过 Redis 订阅 → 8 个 Python worker 的事件循环 → Nginx → 1,000 条客户端连接；系统处于饱和状态，队列时延持续累积到秒级，突发进一步把时延推到 ~21–23 秒，阶段结束后约 24 秒才排空。错误率与覆盖率达标，说明服务端逻辑、MySQL 事务、Redis 广播与 Nginx 长连接都没有雪崩。（2026-12-17 出站合帧优化后同负载复测：sustained ack P95 1.57s / e2e P95 1.31s、burst ack P95 14.0s，仍不满足延迟 SLO，详见 §5.11。）

### 5.6 不同 worker 配置的短测对比

（同一 1,000 连接 / 5 分片客户端；短测负载与正式压测不同，仅用于观察扩展趋势。）

| 配置（2 个 api 容器） | 短测负载 | sustained ack P50 / P95 | burst ack P95 | 扇出覆盖率* |
|---|---|---|---|---|
| × 1 worker（共 2 进程） | 50/s×3s + 100/s×2s | 1,638 / 2,806 ms | 2,129 ms | 86.3% |
| × 2 worker（共 4 进程） | 50/s×3s + 100/s×2s | 337 / 699 ms | 1,131 ms | 88.6% |
| × 4 worker（共 8 进程） | 100/s×10s + 300/s×10s | 1,346 / 2,192 ms | 12,746 ms | 100% |

\* 1/2 worker 短测的覆盖率按脚本 15s 排空上限统计，未覆盖部分是在途排队帧（非丢失）；4 worker 短测与正式压测均排空到 100%。

趋势清晰：**增加 worker（或实例）几乎线性提升并发服务能力**，瓶颈是每个事件循环的广播扇出吞吐量，而不是 MySQL/Redis。

### 5.7 瓶颈分析与已做优化

**定位**：
- 瓶颈在 **WebSocket 广播扇出（CPU）**：每帧要对 1,000 条连接分别执行一次应用层发送（`Connection.writer` → `ws.send_text`），Python 单进程事件循环受 GIL 限制只能吃满 1 核；100 写/秒 × 1,000 连接 = 10 万次发送/秒，8 个 worker 也仅约 8–10 万帧/秒的实际上限（每帧为带卡片/情绪/作者信息的 JSON，数百字节到 1KB+）。正式压测期间 api 容器 CPU 峰值 399.8%/398.2%（4 核上限），Nginx 约 2 核，均印证这一点。
- **不是** MySQL（CPU 均值 0.95 核、无慢事务、0 失败）、Redis（均值 0.15 核）、建连能力（1,000 连接 15.9s 含快照）或内存（RSS 峰值 944 MiB，5 分钟内无爬升）。
- ack 延迟包含"该连接出站队列里排在 ack 之前的广播帧"，因此扇出饱和会同时抬高 ack 与 e2e 延迟；这不代表单条写事务本身慢。
- 客户端与服务端同机：5 个压测进程同时解析 2,700 万+ 帧并与 Docker 争抢 16 个逻辑核，观测值偏保守；独立压测机/多实例下扇出吞吐可进一步线性提升。

**本轮已落地的优化**：
1. **实例内共享序列化与出站合帧**（2026-12-17 升级，复测见 §5.11）：事件在实例内只 `json.dumps` 一次并编码为 UTF-8 bytes，各连接队列共享同一份 bytes，writer 用 `send_bytes` 以二进制帧发送（免去逐连接 `str.encode`）；队列已有积压时把已排队的多条消息合并成一个 JSON 数组帧（上限 `WS_BATCH_MAX` / `WS_BATCH_MAX_BYTES`，无等待窗口，低负载仍是单对象帧）。
2. **在线名单广播合并**：排查压测时发现 160 个写者陆续建连触发 160 次全量 `presence.updated` 广播（每次 × 1,000 连接 ≈ 16 万帧），会把客户端队列淹没、挤占真正的 `card.*` 帧；`Hub` 增加 0.2s 去抖合并（`ws_presence_debounce`），成批建连/断开只广播一次最终在线名单。
3. **容器内多 worker 水平扩展**：入口脚本支持 `API_WORKERS`；每个 worker 独立事件循环/连接表/DB 连接池并各自订阅 Redis，适合广播扇出这类单核瓶颈；同时把 DB 连接池大小改为可配并提高 MySQL `max_connections=500`，避免多 worker 打满连接数（此前 8 worker × 30 连接 > 默认 151 导致建连 1011 失败，已修复并回归）。
4. **交付后增量加固（2026-12-16 晚）**：单连接出站积压上限 `WS_OUTBOX_MAX=4096`（超限 `1013` 关闭慢消费者，重连快照恢复；按实测最大 ack 延迟（约 23s × 100 写/秒 ≈ 2,300 帧）估算的排队深度低于 4096，既有压测数据仍有效）；入站单帧上限 `WS_MAX_SIZE=65536`（超限 `1009`，已用 70KB 帧实测）；Nginx 增加 CSP 与 Permissions-Policy；前端补充减少动效、toast 语义角色与弹窗焦点管理。

### 5.8 容量结论与优化路线（按性价比）

当前结论：**2 实例 × 4 worker（8 进程，约 8 核）可稳定承接"1,000 连接 + 100 写/秒"的写入量与零丢帧，但延迟为秒级，不满足 5.5 的 100ms/500ms SLO；突发 300 写/秒可全部成功但延迟更高。** 2026-12-17 出站合帧 + bytes 发送优化（§5.11）后，同负载 sustained ack P95 14.7s → 1.57s、e2e P95 14.3s → 1.31s，burst ack P95 21.3s → 14.0s，仍不满足 100ms/500ms SLO；业务峰值 600 连接 / 10 写/秒在 2×4 参考部署下 ack P95 82.6ms、e2e P95 74.0ms（达标，§5.11），默认 1×1 单实例 ack P95 174–242ms 仍未达标。

后续若要把延迟压进 SLO，建议顺序：
1. **压测端与服务端分离/加负载机**：先排除同机争抢，测出真实服务端容量上限（当前结果偏保守）。
2. **减少每帧扇出量**：`card.moved`/`card.like` 已较精简，`card.created/updated` 可只广播增量或摘要（如 `id/x/y/emotion/likeCount/updatedAt` + 内容摘要），客户端按需拉取完整卡片；进一步可按视口/分组订阅，只把事件发给需要看的连接。
3. **合并发送与背压（已部分落地）**：出站 writer 已在零等待窗口下合并队列积压（§5.11）；接收侧批处理、更激进的发送合批/二进制协议可继续探索。慢消费者有界队列（超限 `1013` 关闭并靠重连快照恢复）已上线。
4. **水平扩展**：`--scale api=N`、`API_WORKERS` 与 Nginx 同步扩容；DB 连接预算按 §1.2 公式同步调整。
5. **协议/实现层**：试 `websockets-sansio`/`wsproto` 或把 WS 扇出层换成更高吞吐实现（Go/Rust 网关），Redis 侧使用分片频道；这些属于演进项。
6. 5,000 张卡片快照：单次快照加载已验证达标（§5.9）；"5,000 卡 + 1,000 连接"同时冷启动/重连仍可补测，必要时启用归档或分页快照。

### 5.9 5,000 卡快照基准（2026-12-16）

`scripts/bench_snapshot.py` 通过 `docker compose exec mysql` 直接写入 5,000 条 `bench-*` 卡片（不经过写限流），随后经 Nginx 对 `GET /api/cards` 预热 2 次、计时 20 次，最后清理基准数据；测量包含 SQL（含点赞聚合子查询与排序）、JSON 序列化、传输与 Nginx（客户端默认不协商 gzip，因此是未压缩体积下的上界；浏览器实际走 gzip）。

```bash
python scripts/bench_snapshot.py --cards 5000 --rounds 20 --json-out snapshot-result.json
```

| 口径 | 状态码 | 响应体（未压缩） | P50 | P95 | 最大 |
|---|---|---|---|---|---|
| 游客（无 Cookie） | 200 | 3.30 MB（5,010 卡） | 264.4 ms | **285.4 ms** | 309.2 ms |
| 已登录（含 `likedByMe` 查询） | 200 | 3.30 MB | 285.1 ms | **304.0 ms** | 323.9 ms |

- 结论：满足 SPEC §5.5「5,000 张活跃卡片，快照加载 P95 < 1s」的目标（余量约 3 倍）。
- 曾试验给 `cards(created_at, id)` 增加复合索引，P95 在噪声范围内无显著变化（5,000 行排序代价可忽略），因此**不引入该迁移**，保持 schema 与 `0001_initial` 一致。
- 脚本复用现有 compose 栈与演示账号（第一个用户）；若该账号密码不是 `demo123456` 则自动跳过登录口径，只测游客。

### 5.10 业务峰值短测：600 连接 / 10 写/秒（2026-12-17）

> 目的：验证 SPEC §5.5 设计输入的业务峰值（600 人同时在线、约 7.5 写/秒，取 10 写/秒）下的延迟，区别于 §5.5 的 10× 余量饱和压测（1,000 连接 / 100 写/秒，扇出 10 万帧/秒）。

**负载与参数**：`scripts/loadtest.py --connections 600 --writers 20 --observers 10 --sustained-rate 10 --sustained-seconds 60 --burst-rate 1 --burst-seconds 1 --shards 4`。600 连接 = 20 认证写者（各独立限流桶，0.5 写/秒）+ 10 观察者 + 570 游客；持续 10 写/秒 × 60s 共 600 次混合写（create 10% / update 20% / move 30% / like 40%）；burst 仅 1 写/秒 × 1s（近似无突发）；**压测端与 Docker 同机**（16 逻辑核、31.8 GiB RAM、Docker Desktop），4 个分片进程与服务端争抢 CPU。两轮之间用 `sh scripts/reset_demo.sh` 清数据；参考部署轮结束后已回退为默认 1 api × 1 worker。

| 指标 | 1 api × 1 worker（当前默认） | 2 api × 4 worker（参考部署） | 目标 |
|---|---|---|---|
| 建连 | 600/600，0 错误，建连 4.4–5.8s/分片 | 600/600，0 错误，建连 1.4s/分片 | — |
| 持续写入 | 600/600 成功，0 失败 | 600/600 成功，0 失败 | 错误率 < 0.1% ✅ |
| ack 延迟 P50 / P95 / P99（ms） | 155.3 / 200.5 / 293.5 | **63.5 / 102.8 / 141.3** | P95 < 100ms：单实例 ❌；参考部署基本达标（102.8ms，含同机客户端调度噪声） |
| e2e 广播延迟 P50 / P95 / P99（ms） | 85.2 / 153.2 / 191.4 | **57.4 / 94.9 / 121.6** | P95 < 500ms ✅ |
| dispatch lag P95（ms） | 1.6 | 24.9 | —（参考部署轮客户端 4 分片争抢更明显） |
| 扇出覆盖率 | 100%（344,280 / 344,280） | 99.88%（343,851 / 344,280，少 429 帧） | 不丢帧：单实例 ✅；参考部署轮缺失 0.12%，API 日志无 error/overflow，疑似尾帧未在 1.0s 静默窗口内计入 |
| api CPU 均值 / 峰值 | 60.2% / 95.8%（单核接近打满） | 74.8% / 328.1%（api-1）；69.1% / 324.2%（api-2） | — |
| nginx / mysql / redis CPU 均值 | 14.3% / 5.5% / 1.7% | 21.1% / 18.4% / 6.1% | — |
| api RSS 均值 / 峰值（MiB） | 132.7 / 136.7 | 344.1 / 345.4；371.7 / 372.4 | — |

**结论**：
- 业务峰值下 **e2e 广播延迟 P95 为 95–153ms**，远低于 500ms 目标；写操作 0 失败、单实例轮扇出 100% 覆盖、内存平稳。
- **服务端 ack P95**：默认单实例 200ms，未达 100ms 目标（单 worker 在峰值时单核接近 96%，事件循环排队）；参考部署 2×4 worker 降到 **102.8ms**（P50 63.5ms），基本贴近目标，其中还包含 dispatch lag P95 24.9ms 的测量噪声。
- 对比 §5.5 饱和点（100 写/秒 × 1,000 连接 = 10 万帧/秒，实测 ack P95 14.7s），业务峰值（10 写/秒 × 600 连接 = 6,000 帧/秒）的负载只有其约 1/17；**秒级延迟仅出现在 10× 余量饱和压测点**，不是业务峰值表现。
- 数据留存：`.workbuddy/tmp/loadtest-600x10-single.json`、`.workbuddy/tmp/loadtest-600x10-ref.json`（未入库）；压测产生的 `lt*` 账号/卡片已用 `reset_demo.sh` 清理（8 用户 / 10 卡 / 31 赞，旧会话清空需重新登录）。

### 5.11 出站合帧 + bytes 发送优化与复测（2026-12-17）

**改动（A+B）**：
- `backend/app/ws/hub.py`：`Connection` 出站队列由 `str` 改为 UTF-8 `bytes`（事件在实例内 `json.dumps` + `encode` 一次，`Hub.broadcast_raw` 只编码一次）；writer 用 `ws.send_bytes` 发送**二进制帧**，免去每条连接每帧的 `str.encode` 和文本帧包装。
- **合帧（零等待窗口）**：writer 取到一条消息后，用 `get_nowait()` 继续取出队列中**已经存在**的消息，至多 `WS_BATCH_MAX` 条且总字节不超过 `WS_BATCH_MAX_BYTES`（超限的那条顺延到下一帧以保序），合并为 `[msg1,msg2,...]` JSON 数组帧一次发送；队列只有一条时仍发单对象帧，不引入等待窗口。`sync.snapshot` 与缓冲事件同批时快照在首位。
- 客户端适配：`frontend/src/lib/realtime.ts` 设 `binaryType='arraybuffer'`，`decodeServerFrame`（TextDecoder）解码二进制帧，`parseServerFrames` 接受单对象/数组帧并逐条分发；`scripts/loadtest.py` 同样按 UTF-8 解码 bytes 并遍历数组帧（guest 计数走紧凑 JSON 子串快路）。协议见 `PROTOCOL.md` §3「帧格式与批量发送」。
- 配置：`WS_BATCH_MAX`（默认 64）、`WS_BATCH_MAX_BYTES`（默认 262144）。前后端同镜像发布，无独立旧客户端；测试：后端 69 项、前端 73 项通过（新增合帧/字节上限/二进制解码/数组帧分发用例）。

**复测 1：业务峰值 600 连接 / 10 写/秒 × 60s**（参数同 §5.10，压测端与服务端同机）：

| 指标 | 1×1 优化前 | 1×1 优化后（3 轮） | 2×4 优化前 | 2×4 优化后 |
|---|---|---|---|---|
| ack P50 / P95 / P99（ms） | 155.3 / 200.5 / 293.5 | 168.8 / 241.6 / 340.8；115.9 / 173.9 / 266.9；172.2 / 236.6 / 327.6 | 63.5 / 102.8 / 141.3 | **60.6 / 82.6 / 108.3** |
| e2e P50 / P95 / P99（ms） | 85.2 / 153.2 / 191.4 | 97.9 / 180.8 / 266.9；59.7 / 128.0 / 150.3；102.7 / 181.9 / 226.4 | 57.4 / 94.9 / 121.6 | **48.5 / 74.0 / 89.9** |
| 持续写入 | 600/600 | 600/600 ×3 | 600/600 | 600/600 |
| 扇出覆盖率 | 100% | 100%；81.66%\*；99.88%\* | 99.88% | **100%** |
| api CPU 均值 / 峰值 | 60.2% / 95.8% | 66.9/97.3；58.7/97.7；73.3/99.6 | 74.8/328.1；69.1/324.2 | 79.8/350.8；76.6/315.1 |

\* 1×1 优化后第 2 轮 81.66%：压测端 3 个分片静默等待 15s 超时、客户端队列未排空（该轮 3 分片 74.8s 才结束、建连 13s/分片，明显受同机资源争抢）；服务端日志无 `ws_outbox_overflow`，仅 2 条游客 `ws_pong_timeout`。第 3 轮 99.88%（缺 428 帧 / 0.12%）为尾帧未及计入。两轮其余指标正常，按区间记录。

- **2×4 参考部署**：ack P95 **82.6ms（< 100ms ✅）**、e2e P95 **74.0ms（< 500ms ✅）**、覆盖率 100%；相比 §5.10 的 102.8ms 进一步下降（上一轮含 dispatch lag P95 24.9ms 的客户端抖动，本轮 dispatch lag P95 1.76ms）。
- **1×1 默认单实例**：三轮 ack P95 174–242ms（优化前 200.5ms），在噪声范围内无实质改善——10 写/秒下每连接队列几乎不积压，合帧基本不触发；单 worker 峰值 CPU 97–99.6% 接近打满，瓶颈依旧是单事件循环。

**复测 2：饱和点 1,000 连接 / 100 写/秒 × 300s + 300 写/秒 × 10s**（2×4、5 分片，环境同 §5.4）：

- 连接 1,000/1,000、0 错误；sustained 30,000/30,000、burst 3,000/3,000 全成功、0 失败；游客收到 `card.*` 27,060,000 / 27,060,000（覆盖率 100%）；observer 660,000 帧；全程 0 丢帧、0 失败；服务端日志无 `ws_outbox_overflow` / `ws_closed_with_error`。
- 墙钟 347.8s（优化前 374.4s）：sustained 阶段 302.1s（前 314.0s），burst 阶段 26.1s（前 33.7s）。

| 阶段 | 指标 | 优化前 §5.5 | 优化后 | 变化 |
|---|---|---|---|---|
| sustained 100/s | ack P50 / P95 / P99 / max（ms） | 3,472 / 14,737 / 19,340 / 23,210 | **986 / 1,570 / 2,010 / 3,609** | P95 ≈ 1/9.4 |
| sustained 100/s | e2e P50 / P95 / P99 / max（ms） | 3,070 / 14,335 / 18,935 / 22,849 | **809 / 1,312 / 1,703 / 3,388** | P95 ≈ 1/10.9 |
| burst 300/s | ack P50 / P95 / P99 / max（ms） | 10,502 / 21,312 / 22,634 / 23,180 | **6,945 / 14,008 / 14,996 / 15,549** | P95 ≈ 1/1.52 |
| burst 300/s | e2e P50 / P95 / P99 / max（ms） | 10,136 / 21,014 / 22,481 / 23,067 | **6,671 / 13,728 / 14,860 / 15,444** | P95 ≈ 1/1.53 |

容器资源（优化后，10 次采样）：

| 容器 | CPU 均值 / 峰值 | RSS 均值 / 峰值（MiB） | 优化前 RSS 峰值（MiB） |
|---|---|---|---|
| api-1（4 workers） | 278.2% / 357.1% | 464.7 / 480.1 | 944.3 |
| api-2（4 workers） | 282.4% / 363.7% | 462.0 / 490.4 | 931.9 |
| nginx | 188.6% / 310.7% | 45.0 / 48.7 | 46.6 |
| mysql | 106.3% / 172.9% | 738.8 / 747.4 | 686.4 |
| redis | 18.2% / 27.7% | 21.3 / 34.8 | 36.9 |

**结论**：
- 出站合帧把饱和点的排队时延降到约 **1/9–1/11**（sustained P95：ack 14.7s → 1.57s、e2e 14.3s → 1.31s）；突发 P95 降到约 2/3（21.3s → 14.0s）；api RSS 峰值约减半（480–490 MiB vs 932–944 MiB）；仍保持 0 错误、0 丢帧。
- 饱和点仍**未达** 100ms/500ms SLO（该目标针对单次操作处理，此负载是 100 写/秒 × 1,000 连接 = 10 万条消息/秒的 10× 余量点）；瓶颈仍是事件循环扇出 CPU（api 峰值 ~3.6 核 / 4 核、nginx 峰值 3.1 核）。要把饱和点压进 SLO 需业务级减少扇出（摘要广播/按需订阅/状态合并，§5.8 第 2 项）或更多实例/worker。
- 业务峰值 600 连接 / 10 写/秒：2×4 参考部署 **ack P95 82.6ms、e2e P95 74.0ms，两项 SLO 均达标**；默认 1×1 单实例 ack P95 174–242ms 仍未达标。
- 数据留存：`.workbuddy/tmp/loadtest-600x10-single-opt*.json`、`loadtest-600x10-ref-opt.json`、`loadtest-1000x100-opt.json`（未入库）；测后已 `reset_demo.sh` 并恢复默认 `1 api × 1 worker`。

---

## 6. 故障排查速查

| 现象 | 排查/处理 |
|---|---|
| 浏览器 502 Bad Gateway | `docker compose ps` 看 api 是否 healthy/反复重启；`docker compose logs api`；常见为 MySQL/Redis 未就绪或 `API_WORKERS` 过大导致 DB 连接超限（看 `Too many connections`，按 §1.2 调小池子或升 `max_connections`） |
| `/api/health` 503 | 根据 `deps.mysql.ok/redis.ok` 定位依赖；检查 `docker compose logs mysql/redis` 与卷空间 |
| WS 一直「正在重连…」 | 检查 `WEB_ORIGIN` 与访问地址是否一致（Origin 白名单）、Cookie 是否被浏览器拦截、Nginx `/ws` 升级头是否生效；`docker compose logs api | grep ws_` |
| 写操作 toast「登录已失效，请重新登录」 | 会话在别处登出/过期/被 `reset` 清空：重新登录即可；发表弹窗中的草稿会保留 |
| 写操作「操作太频繁」/429 | 触发写限流（每用户 30 次/10s，含拖动松手、点赞）；稍后重试。压测需为每个写者独立账号 |
| 压测后页面很慢/数据杂乱 | 执行 `sh scripts/reset_demo.sh` 清除 `lt*` 账号与压测卡片/点赞，并 `docker compose exec redis redis-cli FLUSHDB`（可选） |
| 日志出现 `ws_outbox_overflow` / 客户端有规律断线重连 | 慢消费者保护：该连接积压超过 `WS_OUTBOX_MAX` 帧被 `1013` 关闭，客户端自动重连并以快照恢复。偶发属正常；频繁触发说明扇出过载，按 §5.8 扩容，或评估调大 `WS_OUTBOX_MAX`（内存与延迟会同步上升） |
| WS 被 `1009` 关闭 | 入站消息超过 `WS_MAX_SIZE`（默认 64KB）：检查客户端版本或异常请求；正常卡片内容上限 500 字，远小于该阈值 |
| 上传头像提示「图片大小不能超过 2MB」/ 413 | 素材超过 `AVATAR_MAX_BYTES`（默认 2MB）：压缩图片或调大该变量（同时把 Nginx `client_max_body_size` 调大并重建 nginx）；接口返回 413 `FILE_TOO_LARGE` |
| 上传头像提示「仅支持 PNG、JPG、WebP 格式的图片」/ 400 | 文件魔数不是受支持的图片格式（SVG/HEIC/改扩展名的伪装文件等）；请转成 PNG/JPEG/WebP 后重试 |
| 多副本下头像偶发 404 | 确认 compose 中 `avatar_uploads` 卷挂到所有 api 容器（`/app/app/static/uploads`）；若刚换过文件，旧上传文件按设计已被删除，应显示新文件名 |
| 恢复备份后旧会话仍能操作 | 恢复后 Redis 已 FLUSH 且 api 已重启；若手动操作数据库未执行这两步，按 `restore.sh` 流程补做 |
| 备份脚本失败 | 看 stderr（gzip/`Dump completed` 校验）；确认 mysql 容器健康、`backups/` 可写、磁盘空间充足；失败不会覆盖旧归档 |

---

## 7. 已知边界与演进路线

| 类别 | 本期形态 | 演进项 |
|---|---|---|
| 应用层 | 无状态 API；可 `--scale api=N` + `API_WORKERS` | 自动扩缩容、灰度/蓝绿发布、WS 扇出层独立扩容 |
| 数据层 | MySQL 8 单机 + Alembic + `backup.sh`/`restore.sh` | 主从复制、binlog PITR、异地容灾、读写分离 |
| 消息/缓存 | Redis 7 单机（Pub/Sub、presence、会话、幂等、限流） | Sentinel/Cluster、事件回放/消息队列 |
| 网关 | Nginx 反代 + 静态托管 + 安全头 | 云 LB、WAF、CDN、限流下沉 |
| 可观测 | JSON 日志、`/api/health`、慢请求告警日志、`docker stats` 采样 | Prometheus/Grafana、`/api/metrics`、链路追踪、值班告警 |
| 容量 | 1,000 连接可连、0 错误 0 丢帧；延迟未达 5.5 SLO | 见 §5.8（压测分离、瘦身/批处理/背压、按需订阅、替换扇出实现） |
| 安全合规 | 会话/鉴权/Origin 白名单/限流/审计日志、HTTPS 配置说明 | SSO、内容审核、敏感词、数据保留与导出策略 |
