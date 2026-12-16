# 实时评论墙（WishingWall）

多人实时协作的评论墙：Vue 3 + FastAPI + MySQL + Redis，支持 WebSocket 实时同步、多实例横向扩展与情绪着色。

> 当前进度：**M2 静态墙与交互**（M1 基础设施 + 设计还原的静态墙、登录/注册、发表/编辑、拖动、点赞、REST 卡片接口）。
> 下一步：M3 实时同步与多实例（`/ws` + Redis Pub/Sub + presence）。完整需求见 `docs/SPEC.md`，执行计划与完成记录见 `docs/PLAN.md`。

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

## 已实现接口（M1–M2）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 检查 MySQL / Redis 连通性，返回实例主机名与延迟；异常返回 503 |
| POST | `/api/auth/register` | 注册（账号 3–20 位字母/数字/下划线/中文，密码 6–30 位），成功后自动登录 |
| POST | `/api/auth/login` | 登录（`remember: true` 时 Cookie 30 天有效，否则浏览器会话级）；错误统一提示「账号密码错误！」 |
| POST | `/api/auth/logout` | 登出，服务端会话立即失效 |
| GET | `/api/auth/me` | 当前登录用户；未登录返回 401 |
| GET | `/api/cards` | 卡片快照 `{cards,total,updatedAt,likedCardIds}`（匿名可读） |
| GET | `/api/cards/{id}` | 单张卡片（匿名可读） |
| POST | `/api/cards` | 发表卡片（登录；内容白名单净化、1–500 字、坐标钳制；201） |
| PATCH | `/api/cards/{id}` | 编辑自己的卡片（登录 + 作者校验；403） |
| POST | `/api/cards/{id}/move` | 移动自己的卡片（登录 + 作者校验；坐标钳制） |
| POST | `/api/cards/{id}/like` | 点赞/取消点赞（登录；不能赞自己的卡；切换返回 `{cardId,count,liked,meta}`） |

错误响应统一为 `{"code": "...", "message": "..."}`（如 `VALIDATION` / `UNAUTHENTICATED` / `FORBIDDEN` / `CONFLICT` / `RATE_LIMITED`）。
M2 的写接口为 REST（供单人交互与联调）；M3 接入 `/ws` 后写操作统一走 WebSocket。

## 已实现页面与交互（M2）

- 打开首页即是 1820×1010 逻辑画布（按窗口等比缩放），10 条示例卡片带三色情绪底、胶带、旋转、作者/时间/点赞。
- 未登录为只读预览：点赞/新增/编辑/拖动会弹登录框；右上角为「注册 / 登录」。
- 注册或登录后：点工具栏 `+` 再点画布空白处弹出「发表新想法」（600 宽，6 种格式，`n/500` 计数，Esc/遮罩关闭）；
  作者可点「编辑」或双击改自己的卡片；工具栏「小手」下可拖动自己的卡片；心形点赞他人卡片，刷新后保持。
- 接近 500 字的长卡片在卡片内折叠为 10 行，可「展开 / 收起」。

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
npm test           # Vitest（jsdom）：坐标换算、配色、净化、卡片与侧栏组件
npm run build      # vue-tsc 类型检查 + 生产构建
```

## 目录结构

```
backend/            FastAPI 应用、Alembic 迁移、测试
frontend/           Vue 3 + TypeScript + Vite
deploy/             nginx 配置、api 容器入口脚本
scripts/            重置数据等运维脚本
docs/               SPEC.md（需求与验收）、PLAN.md（执行计划）
```
