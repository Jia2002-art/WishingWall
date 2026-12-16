# 实时评论墙（WishingWall）

多人实时协作的评论墙：Vue 3 + FastAPI + MySQL + Redis，支持 WebSocket 实时同步、多实例横向扩展与情绪着色。

> 当前进度：**M1 基础设施与骨架**（compose、数据库迁移、认证、种子数据、健康检查、前端占位页）。
> 完整需求见 `docs/SPEC.md`，执行计划见 `docs/PLAN.md`。

## 一键启动

前置：Docker Desktop（含 Docker Compose v2）。

```bash
docker compose up -d --build
```

打开 <http://localhost:8088>（端口可通过 `.env` 的 `WEB_PORT` 修改；`.env.example` 有全部可配置项，默认值可直接跑）。

首次启动会自动：等待 MySQL/Redis 就绪 → Alembic 迁移建表 → 幂等写入演示数据（8 个账号 + 10 条示例评论）。

多实例（验证跨实例广播时用）：

```bash
docker compose up -d --build --scale api=2
```

## 演示账号

统一密码：`demo123456`

| 账号 | 昵称 |
|---|---|
| `zhaoxin` | 赵欣 |
| `cuixiaolin` | 崔晓琳 |
| `wuchangshuo` | 吴昌硕 |
| `dongqichang` | 董其昌 |
| `wangmeili` | 王美丽 |
| `liu` | 刘 |
| `z_demo` | Z |
| `c_demo` | C |

重置演示数据（清空业务数据并重新写入种子，同时清掉登录会话）：

```bash
sh scripts/reset_demo.sh
```

## 服务与端口

| 服务 | 说明 | 宿主端口 |
|---|---|---|
| nginx | 前端静态资源 + `/api`、`/ws` 反向代理 | `${WEB_PORT:-8088}` |
| api | FastAPI（默认 1 个实例，可 `--scale api=2`），不直接暴露端口 | — |
| mysql | MySQL 8.0，数据卷 `mysql_data` | 仅内网 |
| redis | Redis 7，AOF 持久化，数据卷 `redis_data` | 仅内网 |

## M1 已实现接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 检查 MySQL / Redis 连通性，返回实例主机名与延迟；异常返回 503 |
| POST | `/api/auth/register` | 注册（账号 3–20 位字母/数字/下划线/中文，密码 6–30 位），成功后自动登录 |
| POST | `/api/auth/login` | 登录（`remember: true` 时 Cookie 30 天有效，否则浏览器会话级）；错误统一提示「账号密码错误！」 |
| POST | `/api/auth/logout` | 登出，服务端会话立即失效 |
| GET | `/api/auth/me` | 当前登录用户；未登录返回 401 |

错误响应统一为 `{"code": "...", "message": "..."}`（如 `VALIDATION` / `UNAUTHENTICATED` / `CONFLICT` / `RATE_LIMITED`）。

## 开发与测试

后端（在容器内跑测试，自带 MySQL/Redis 网络）：

```bash
# 单元测试
docker compose exec api pytest -q
# 集成测试（注册/登录/登出全流程，需要 MySQL + Redis）
docker compose exec -e RUN_INTEGRATION=1 api pytest -q
```

前端：

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173，/api 与 /ws 代理到 localhost:8000
npm run build
```

## 目录结构

```
backend/            FastAPI 应用、Alembic 迁移、测试
frontend/           Vue 3 + TypeScript + Vite
deploy/             nginx 配置、api 容器入口脚本
scripts/            重置数据等运维脚本
docs/               SPEC.md（需求与验收）、PLAN.md（执行计划）
```
