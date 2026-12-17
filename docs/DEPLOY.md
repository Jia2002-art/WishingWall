# 部署手册（DEPLOY）

面向**首次拿到代码的部署者/验收者**：照着本文可以在 5 分钟内把完整系统跑起来并验证。
更深入的日常运维、容量压测与故障处理见 [`OPERATIONS.md`](OPERATIONS.md)，架构与协议见 [`ARCHITECTURE.md`](ARCHITECTURE.md) / [`PROTOCOL.md`](PROTOCOL.md)。

---

## 1. 交付物一览

| 路径 | 内容 |
|---|---|
| `backend/` | FastAPI 后端：REST / WebSocket、MySQL（Alembic 迁移）、Redis、情绪引擎、测试；`Dockerfile` 在目录内 |
| `frontend/` | Vue 3 + TypeScript + Vite 前端；`Dockerfile` 多阶段构建并托管到 Nginx |
| `deploy/` | `nginx.conf`（静态托管 + `/api`、`/ws` 反代 + 安全头）、`docker-entrypoint-api.sh`（等依赖 → 迁移 → 种子 → uvicorn） |
| `docker-compose.yml` | 四个服务：`nginx` / `api` / `mysql` / `redis`，含健康检查、日志轮转、命名卷 |
| `.env.example` | 全部可配置环境变量及默认值（复制为 `.env` 后生效） |
| `scripts/deploy.sh` | 一键部署：预检 → 生成 `.env` → 构建启动 → 等待健康 → 打印访问信息 |
| `scripts/smoke.sh` | 部署后冒烟检查（入口、依赖健康、静态页、只读接口、401、安全头、WS 升级握手） |
| `scripts/backup.sh` / `restore.sh` / `reset_demo.sh` / `verify.sh` | 备份（SQL + 上传头像）、恢复、重置演示数据、一键回归测试 |
| `scripts/loadtest.py` / `bench_snapshot.py` / `emotion/` | 压测脚本、快照基准、情绪模型重训/导出与数据 |
| `docs/` | `DEPLOY.md`（本文）、`SPEC.md`（需求与 AC-01~32）、`PLAN.md`（执行记录）、`ARCHITECTURE.md`（架构）、`PROTOCOL.md`（实时协议）、`OPERATIONS.md`（运维与容量实测） |
| `.github/workflows/ci.yml` | CI：后端容器内 pytest + 前端 Vitest / 类型检查 / 构建 |

交付物只依赖 Docker，不需要在宿主机安装 Python、Node.js、MySQL 或 Redis。

---

## 2. 前置条件

- **Docker Desktop**（Windows / macOS）或 **Docker Engine 24+**（Linux），带 **Docker Compose v2**（命令为 `docker compose`，不是旧的 `docker-compose`）。
- 可用资源建议：**2 核 CPU / 4 GB 内存 / 5 GB 磁盘**（首次构建前端镜像需要下载 npm 依赖）。
- 宿主机端口 `${WEB_PORT:-8088}` 空闲。
- 首次构建需能访问 Docker Hub、PyPI、npm 源；离线环境可先在联网机器 `docker compose build` 后通过 `docker save` / `docker load` 导入镜像（MySQL/Redis 基础镜像同理）。
- Windows 下执行 `sh` 脚本请使用 **Git Bash**（或直接运行等价的 `docker compose` 命令，见 §3.2）。

---

## 3. 快速开始

### 3.1 一键部署（推荐）

在项目根目录执行：

```bash
sh scripts/deploy.sh
```

脚本依次完成：

1. 检查 Docker 与 Compose v2 可用、Docker 守护进程在运行；
2. 若没有 `.env`，从 `.env.example` 复制一份（默认值可直接用于本地演示）；
3. `docker compose up -d --build --scale api=1` 构建并启动四个服务；
4. 轮询 `http://localhost:8088/api/health` 直到返回 `"status":"ok"`（最长约 3 分钟）；
5. 打印访问地址、健康检查地址、演示账号与常用运维命令。

启动后打开 **<http://localhost:8088>** 即可。首次启动 `api` 容器入口脚本会自动：等待 MySQL/Redis healthy → 执行 Alembic 迁移建表 → 幂等写入演示数据（8 个账号 + 10 条示例评论 + 31 个点赞）。

常用参数（均可组合）：

```bash
sh scripts/deploy.sh --no-build          # 复用已有镜像，不重新构建
sh scripts/deploy.sh --port 9000         # 更换宿主端口（同步更新 WEB_ORIGIN）
sh scripts/deploy.sh --scale 2           # 2 个 api 实例（多实例广播验收）
sh scripts/deploy.sh --workers 4         # 每个 api 容器 4 个 uvicorn worker
sh scripts/deploy.sh --scale 2 --workers 2 --port 8088
```

参数会写回 `.env` 的 `WEB_PORT` / `WEB_ORIGIN` / `API_WORKERS`，后续直接 `docker compose up -d` 也保持一致。

### 3.2 等价的手动命令

```bash
cp .env.example .env                 # 可选：使用默认配置时可跳过
docker compose up -d --build
docker compose ps                    # 4 个容器均应为 healthy
```

Windows PowerShell 等价于直接执行 `docker compose up -d --build`；如需指定 worker：`$env:API_WORKERS=4; docker compose up -d --build`。

### 3.3 演示账号

统一密码：`demo123456`

| 账号 | 昵称 | 账号 | 昵称 |
|---|---|---|---|
| `zhaoxin` | 赵欣 | `wangmeili` | 王美丽 |
| `cuixiaolin` | 崔晓琳 | `liu` | 刘 |
| `wuchangshuo` | 吴昌硕 | `z_demo` | Z |
| `dongqichang` | 董其昌 | `c_demo` | C |

重置为初始演示数据（清空业务数据、上传头像与登录会话）：

```bash
sh scripts/reset_demo.sh
```

---

## 4. 部署后验证

### 4.1 一键冒烟

```bash
sh scripts/smoke.sh                    # 默认检查 http://localhost:${WEB_PORT:-8088}
sh scripts/smoke.sh http://localhost:9000
```

检查项（全部只读，不改数据；全部 PASS 时退出码 0）：

| # | 检查 | 期望 |
|---|---|---|
| 1 | `GET /healthz`（Nginx） | 返回 `ok` |
| 2 | `GET /api/health` | `status=ok`，`mysql.ok=true`、`redis.ok=true` |
| 3 | `GET /` | 返回前端构建产物 `index.html`（含 `<div id="app">`） |
| 4 | `GET /api/cards`（匿名） | 返回快照 `cards` 数组与 `total` |
| 5 | `GET /api/auth/me`（匿名） | HTTP 401，`code=UNAUTHENTICATED` |
| 6 | 响应头 | `X-Content-Type-Options` / `X-Frame-Options` / CSP / `Referrer-Policy` 齐全 |
| 7 | `GET /ws`（WebSocket Upgrade） | 经 Nginx 到 api 返回 `101 Switching Protocols` |

### 4.2 人工验收要点（对应 SPEC AC）

1. 打开首页为 1820×1010 逻辑画布（等比缩放），有 10 条带情绪底色/胶带/旋转的示例卡片与顶部情绪占比条；
2. 未登录只读预览，点赞/新增/编辑/拖动会弹登录框；用 `zhaoxin` 登录后右上角显示昵称与头像；
3. 用 `cuixiaolin` 在另一个浏览器（或无痕窗口）登录：任一端发表 / 编辑 / 拖动 / 点赞，另一端**无需刷新**即时变化；左侧在线栏实时显示两人（同一账号多标签只算一人）；
4. 工具栏「智能整理」→ 三列情绪视图 →「恢复布局」完全还原原坐标与旋转；
5. 作者只能编辑/拖动自己的卡片，不能赞自己的卡，尝试改别人的卡片会提示无权限；
6. 用 `sh scripts/verify.sh` 跑完整回归（后端 pytest + 前端 Vitest + 构建，需栈已启动且已 `cd frontend && npm ci`）；
7. 多实例：`docker compose up -d --scale api=2` 后重复第 3 步，跨实例仍可实时同步（详见 `docs/OPERATIONS.md` §5.2）。

当前基线（2026-12-17）：后端 69 passed、前端 73 passed、`vue-tsc` + Vite 构建通过；业务峰值 600 连接 / 10 写/秒在参考部署（2 api × 4 worker）下 ack P95 82.6ms、端到端 P95 74.0ms，均满足 SLO（详见 `docs/OPERATIONS.md` §5.10、§5.11）。

---

## 5. 配置说明

全部变量及默认值见 `.env.example`；部署相关最常用的几项：

| 变量 | 默认 | 说明 |
|---|---|---|
| `WEB_PORT` | `8088` | 宿主入口端口（Nginx 80 映射） |
| `WEB_ORIGIN` | `http://localhost:8088` | 站点对外 Origin，用于 WebSocket Origin 白名单；**必须与浏览器实际访问的协议+域名+端口一致**（改端口/上域名时同步修改） |
| `COOKIE_SECURE` | `false` | 仅 HTTPS 站点设为 `true`（Cookie 加 `Secure`） |
| `APP_ENV` / `LOG_LEVEL` | `production` / `INFO` | 日志级别等 |
| `API_WORKERS` | `1` | 每个 api 容器的 uvicorn 进程数；广播扇出为单进程 CPU 密集，建议容器 ≥4 核时设 2–4 |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | `10` / `20` | 每 worker 独立连接池；连接预算：`api 实例数 × API_WORKERS × (DB_POOL_SIZE + DB_MAX_OVERFLOW) < MySQL max_connections(500)` |
| `EMOTION_ENGINE` | `model` | 情绪引擎：`model` 随包线性小模型（默认）或 `rule` 规则回退（应急，重启容器生效） |
| `WS_OUTBOX_MAX` / `WS_BATCH_MAX` / `WS_BATCH_MAX_BYTES` / `WS_MAX_SIZE` | `4096` / `64` / `262144` / `65536` | 出站队列上限、合帧条数/字节上限、入站帧上限 |
| `AVATAR_MAX_BYTES` | `2097152` | 头像上传上限（2MB）；Nginx `client_max_body_size` 为 3m |
| `MYSQL_ROOT_PASSWORD` / `MYSQL_DATABASE` / `MYSQL_USER` / `MYSQL_PASSWORD` | 演示默认值 | **生产必须用 `.env` 覆盖为强密码**；MySQL/Redis 端口未映射到宿主机 |

修改 `.env` 后重新生效：

```bash
docker compose up -d              # 环境变量变化会自动重建相关容器
# 改密码时注意：MySQL 的 MYSQL_* 只在数据卷首次初始化时生效，
# 已有数据卷需在库内 ALTER USER 或改为挂新卷（见 OPERATIONS §6）
```

---

## 6. 生产部署建议

1. **改默认密码与 Origin**：在 `.env` 中设置强 `MYSQL_ROOT_PASSWORD` / `MYSQL_PASSWORD`，把 `WEB_ORIGIN` 改为实际域名（如 `https://wall.example.com`）。
2. **HTTPS 卸载在外层反代/LB**：在宿主机用 Nginx / Caddy / 云 LB 监听 443 并转发到 `127.0.0.1:8088`，保留 `Upgrade` / `Connection` 头（`/ws` 长连接）与 `X-Forwarded-*` 头，然后设置 `COOKIE_SECURE=true` 并 `docker compose up -d`。
3. **容量**：默认单实例面向演示/小房间；多人房间将 `API_WORKERS` 提到 2–4 或 `--scale api=2`，并按上表核对 DB 连接预算；压测数据与瓶颈分析见 `OPERATIONS.md` §5。
4. **备份**：定时执行 `sh scripts/backup.sh`（默认保留最新 7 份，`BACKUP_DIR` 可改到持久盘）；恢复用 `sh scripts/restore.sh [归档]`。crontab 示例见 `OPERATIONS.md` §3。
5. **只暴露入口端口**：compose 默认只映射 `${WEB_PORT}`，MySQL/Redis 不对外暴露；`redis_data` 开启 AOF，`mysql_data` 持久化业务数据，`avatar_uploads` 保存上传头像，删除容器不会丢数据。
6. **日志**：日志驱动已限制单文件 10MB × 3 份轮转；结构化 JSON 日志用 `docker compose logs api` 查看。
7. **安全基线**：服务端 Session + HttpOnly Cookie、scrypt 密码哈希、登录/写操作限流、WS Origin 白名单、输入净化与长度校验、安全响应头均由应用与 Nginx 默认提供。

---

## 7. 常用运维命令

| 操作 | 命令 |
|---|---|
| 查看状态 / 健康 | `docker compose ps`；`curl -fsS http://localhost:8088/api/health` |
| 查看日志 | `docker compose logs -f api`（或 `nginx` / `mysql` / `redis`） |
| 更新代码后重新部署 | `git pull && sh scripts/deploy.sh`（或 `docker compose up -d --build`） |
| 仅重建后端 / 前端 | `docker compose up -d --build api` / `docker compose up -d --build nginx` |
| 扩缩容 api | `docker compose up -d --scale api=2` |
| 备份 / 恢复 | `sh scripts/backup.sh` / `sh scripts/restore.sh [归档路径]` |
| 重置演示数据 | `sh scripts/reset_demo.sh` |
| 一键回归测试 | `sh scripts/verify.sh` |
| 冒烟检查 | `sh scripts/smoke.sh` |
| 停止（保留数据） | `docker compose down` |
| 停止并**删除数据卷**（慎用） | `docker compose down -v` |
| 完整卸载 | `docker compose down -v --rmi local` |

升级与回滚：升级只需 `git pull` 后重新构建（数据库迁移在启动时由 Alembic 自动执行，迁移均为向前兼容的新增）；回滚代码用 `git checkout <旧提交>` 重新构建，若需回退数据用 `scripts/restore.sh` 导回升级前的备份。

---

## 8. 故障排查（高频）

| 现象 | 处理 |
|---|---|
| `port is already allocated` / 8088 被占用 | `sh scripts/deploy.sh --port 9000`（自动同步 `WEB_ORIGIN`）；或修改 `.env` 后 `docker compose up -d` |
| 浏览器打开 502 Bad Gateway | `docker compose ps` 看 api 是否 healthy；`docker compose logs --tail 100 api`。首次启动需等 MySQL 初始化（约 10–30s） |
| 页面能打开但右上角一直「连接已断开，正在重连…」 | `WEB_ORIGIN` 与访问地址不一致（协议/域名/端口任一不同都会被 Origin 白名单拒绝）；改成实际地址后 `docker compose up -d api` |
| `docker compose up` 卡在构建（npm/pip 下载慢） | 网络问题：配置 Docker 镜像加速/代理后重试；已构建过一次可 `sh scripts/deploy.sh --no-build` |
| 修改代码后行为没变 | 镜像未重建：`sh scripts/deploy.sh`（不要加 `--no-build`），或 `docker compose build api nginx` |
| Windows 下 `sh scripts/deploy.sh` 报错 `$'\r'` | 脚本被 CRLF 化了：用 Git Bash 在仓库根目录执行，或 `git config core.autocrlf input` 后 `git checkout -- scripts`（仓库 `.gitattributes` 已规定 `*.sh eol=lf`） |
| 需要看更多故障场景 | 见 [`OPERATIONS.md`](OPERATIONS.md) §6（健康检查、日志事件、备份失败、头像上传、限流、多副本等） |

---

## 9. 文档索引

- [`../README.md`](../README.md)：项目总览、功能清单、接口表、开发与测试
- [`SPEC.md`](SPEC.md)：需求拆解与验收标准 AC-01~32
- [`PLAN.md`](PLAN.md)：里程碑计划与执行记录
- [`ARCHITECTURE.md`](ARCHITECTURE.md)：架构、数据模型、关键流程、安全与取舍
- [`PROTOCOL.md`](PROTOCOL.md)：REST 与 WebSocket 消息格式、错误码、幂等与帧合批
- [`OPERATIONS.md`](OPERATIONS.md)：配置、巡检、备份恢复、压测实测（§5.10 业务峰值、§5.11 出站合帧优化）与演进路线
