# 实时评论墙 — 执行计划（实施手册）

- 依据：`docs/SPEC.md` v0.3（D1–D9 已确认）
- 当前阶段：**M5 已完成（2026-12-16）**，M1~M5 全部交付；后续为可选 P2 演进项
- 推进方式：每个里程碑都做到"能起、能点、能验"；结束即 `git commit` 并对照验收项（AC）勾选，不在最后一次性联调。

---

## 0. 交付口径（先定死）

| 项 | 口径 |
|---|---|
| 一键启动 | `docker compose up -d --build` → 浏览器打开 `http://localhost:8088`（端口可用 `.env` 的 `WEB_PORT` 改，默认避开 80） |
| 服务组成 | `nginx` / `api`（默认 **1 个实例**，`docker compose up -d --scale api=2` 扩到 2 个） / `mysql:8.0` / `redis:7` |
| 多实例口径 | 架构按无状态写；日常开发 1 个 api 省资源；AC-30 和压测阶段用 `--scale api=2` 跑通并记录 |
| 数据持久化 | MySQL/Redis 用命名卷；`scripts/reset_demo.sh` 恢复初始 8 账号 + 10 卡片 |
| 本机开发 | 后端可选容器内热更 / 本机跑（系统 Python 3.13 可用，**不用** `pytorch2.4.1` 那个 3.8 环境）；前端 `npm run dev` 代理 `/api`、`/ws` 到 compose 或本机 API |
| 环境依赖 | Docker 28.5.1 + Compose v2.40.3、Node 22 已确认可用；端口暴露只用 `WEB_PORT`（8088） |
| 版本管理 | M1 第一步 `git init`，每完成一个里程碑一次提交（`feat(M1): ...`），不跨阶段攒大提交 |

---

## 1. 里程碑总览

| 阶段 | 目标 | 主要产出 | 验证 / 对应 AC | 状态 |
|---|---|---|---|---|
| **M1 基础设施与骨架** | 全栈能起、账号能登、种子在库里、健康检查绿 | compose（nginx/api/mysql/redis）、Alembic 初始迁移、User/Card/Like 模型、注册/登录/登出/me、Redis 会话、种子脚本、`/api/health`、Vite 占位页 | `curl` 健康检查 + 注册登录闭环 + 重启数据不丢；AC-01~05 后端部分、AC-25~26 | **已完成（2026-12-16）** |
| **M2 静态墙与交互** | 不刷新的静态墙 + 全部单人交互可用 | 设计 token、侧栏/顶部计数与时间/画布/工具栏/卡片/登录弹窗/发表弹窗、`/api/cards` CRUD、编辑、拖动、点赞接口 | 手工走查 AC-06~12、AC-19~20；前端单测（坐标换算/配色） | **已完成（2026-12-16）** |
| **M3 实时同步与多实例** | 多人同时操作实时一致，可重连、可跨实例 | `/ws` 鉴权握手、Redis Pub/Sub 广播、presence TTL、`seq`/`epoch`、`opId` 幂等、限流、快照、客户端乐观更新与对账 | 双浏览器双实例手工验证 AC-13~18、AC-30；pytest WS 测试 | **已完成（2026-12-16）** |
| **M4 拓展需求** | 情绪着色、占比条、智能整理 | `EmotionClassifier` 词典引擎 + 样例集测试、卡片情绪色、顶部占比条（最大余数法）、智能整理三列视图 | AC-21~24（含 ≥20 条情绪样例测试） | **已完成（2026-12-16）** |
| **M5 打磨与交付** | 可评审、可复现、有数据说话 | 视觉走查修正、错误/空态、pytest/Vitest 全绿、`loadtest.py` + 实测报告、`backup/restore/reset` 脚本、README/ARCHITECTURE/PROTOCOL/OPERATIONS | AC-25~32 全量核对 | **已完成（2026-12-16）** |

---

## 2. 分阶段执行清单

### M1 基础设施与骨架

1. **仓库初始化**：`git init`、`.gitignore`（node_modules、dist、.env、__pycache__、.venv、volumes）、`.env.example`、目录 `backend/ frontend/ deploy/ scripts/ docs/`。
2. **compose 四服务**：
   - `mysql:8.0`（utf8mb4、healthcheck、命名卷、仅内网不暴露宿主端口）；
   - `redis:7-alpine`（healthcheck、AOF 可选）；
   - `api`（`backend/Dockerfile`；entrypoint：等 MySQL → `alembic upgrade head` → 幂等 seed → `uvicorn`；healthcheck 打 `/api/health`）；
   - `nginx`（多阶段构建前端静态资源；`/api` 与 `/ws` 反代到 `api:8000`，**用 Docker DNS `resolver 127.0.0.11` + 变量式 `proxy_pass`**，否则 `--scale api=2` 时 Nginx 缓存单 IP；`/ws` 配 Upgrade/Connection 与长超时）。
3. **后端骨架**：`config.py`（pydantic-settings 读 env）、`db.py`（async SQLAlchemy 2 + aiomysql）、`redis.py`、模型 `User / Card / Like`（字段按 SPEC §3；`likes(card_id, user_id)` 唯一约束）、Alembic 初始迁移（手写或 autogenerate 后核对）。
4. **认证**：`POST /api/auth/register`（3–20 位账号、6–30 位密码、用户名查重）、`POST /api/auth/login`（错误统一"账号密码错误！"）、`POST /api/auth/logout`、`GET /api/auth/me`；密码 `hashlib.scrypt` 加盐；会话 token 32 字节随机、Redis 存 `sha256(token)` → userId（勾选自动登录 TTL 30 天，否则浏览器会话 cookie）；Cookie `HttpOnly + SameSite=Lax`；登录限流 5 次/分钟（账号/IP）。
5. **种子数据**：幂等写入 8 个演示账号（密码统一 `demo123456`，头像取 `.workbuddy/refs/realtime-comment-wall/figma-images/` 里对应人物图，映射关系在 seed 文件里写清）与 10 条示例卡片（坐标/文案/时间对齐设计稿，情绪标签按 §6.1 预计算并人工校对）；图片复制进 `backend/app/static/avatars/` 或 `frontend/public/avatars/`。
6. **基础设施接口**：`GET /api/health`（MySQL ping、Redis ping + 版本）；JSON 日志中间件（requestId、耗时、慢请求 >200ms 记 warning）。
7. **前端占位**：Vite + Vue3 + TS strict 脚手架，先放一个能显示"服务正常/异常"的占位页，验证 Nginx → 静态资源 → API 全链路。
8. **M1 验证**：
   - 新卷 `docker compose up -d --build` → 4 个服务健康；
   - `curl /api/health` 200；注册 → 登录 → `/api/auth/me` → 登出后 me 401；
   - `docker compose restart` 后数据仍在；
   - `docker compose up -d --scale api=2` 能起两个 api 且 nginx 轮询到两者（看日志）。

**M1 完成标准**：上述验证全过 + pytest（认证/权限基础用例）通过 + 一次 git 提交。

### M2 静态墙与交互

1. **设计 token**：`styles/tokens.css` 按 SPEC §4.1（背景 `#fafafc` 点阵、侧栏 72、卡片 300/圆角 24/阴影、工具栏 172×60/圆角 16、弹窗 400/600 等；字体栈 `PingFang SC, Microsoft YaHei, ...`）；图标全部内联 SVG（从原型语义重绘/导出，不引图标库）。
2. **页面骨架**：左侧在线栏（占位在线列表）、顶部计数 + 右上"已更新"时间、逻辑画布 1820×1010 自适应缩放（按容器等比 scale，坐标换算集中在一个 composable 并写单测）、底部工具栏三键（选择 / 新增 / 拖动）+ "智能整理"入口占位。
3. **卡片组件**：300 宽自适应高度、胶带、轻微旋转、作者头像/昵称/时间、心形点赞（空心/实心 + 计数）、正文富文本渲染（白名单清洗）。情绪底色先按 `/api` 返回的 `emotion` 映射（三色 CSS 变量）。
4. **弹窗**：登录/注册弹窗（400 卡、错误/成功 toast 胶囊、密码显隐、自动登录勾选、协议行）；"发表新想法"弹窗（600×452、6 种富文本格式工具栏、计数与字数上限 500、Esc/遮罩关闭）。
5. **REST 接口**（先单路径跑通，M3 再把写操作挂到 WS 或统一走 WS 写路径——以 SPEC 为准：**写操作走 WS**，REST 提供 `GET /api/cards` 快照、`GET /api/cards/:id`、`GET /api/me` 等读接口；M2 阶段临时提供 REST 写接口用于调试，M3 接入 WS 后保留兼容或移除，在 PR 说明里写清）。
6. **交互**：未登录点击新增/点赞/编辑/拖动 → 弹登录框；作者可编辑、拖动（中心锚点 + 边界钳制 1820×1010）；点赞只能赞别人、可取消、不可赞自己（前后端双重校验）。
7. **M2 验证**：手工走查 AC-06~12、AC-19~20；Vitest 覆盖坐标换算/情绪色映射。

### M3 实时同步与多实例

1. **WS 端点** `/ws`：握手读会话 cookie（游客可连只读）、校验 Origin 白名单、拒绝即关闭；服务端 15s ping、60s 无 pong 断开。
2. **事件协议**：严格按 SPEC §5.2 / §5.3 实现（上行 `card.create/update/move/like` 带 `opId`；下行 `sync.snapshot`、`card.created/updated/moved/like`、`presence.updated`、`meta.updated`、`op.error`）；协议写入 `docs/PROTOCOL.md`。
3. **一致性与多实例**：
   - 写路径唯一：校验（会话/归属/校验/限流/opId 幂等）→ MySQL 事务 → Redis `INCR wall:seq` → `PUBLISH wall:events` → 所有实例（含发起方）订阅端扇出本地连接；
   - `opId` 幂等（`SET NX EX 600`）、每用户写限流 30 次/10 秒、`seq` 连续性与 `epoch` 变化检测、快照整表替换；
   - presence：`presence:conn:{connId}` TTL 30s + 10–15s 续期，断开即删；`wall:presence` 通知 + 5s 兜底对账；同用户多标签去重；>8 人折叠 "+N"。
4. **客户端**：断线指数退避重连（0.5→1→2→4→5s + 抖动）、重连收快照、乐观更新 + ack 对账、拖动松手才发一次、离线提示条。
5. **M3 验证**：`--scale api=2` 下双浏览器/双客户端走 AC-13~18、AC-30；pytest 覆盖越权、点赞幂等/取消、广播、重连补拉、presence 超时。

### M4 拓展需求

1. **情绪引擎**：`backend/app/emotion/`（词典文件 + 否定窗口 + 程度副词 + 标点语气 + 阈值配置）；`EmotionClassifier` 协议便于后续替换；创建/编辑时计算并入库；≥20 条样例集测试（含否定、"但"转折、纯表情），目标准确率 ≥90%，未达标先调词典并在文档如实记录。
2. **情绪着色**：三色变量 `#E1FCE4 / #F2F3F7 / #FFE9EE`，编辑翻转时过渡动画，卡片可带小标签。
3. **占比条**：顶部胶囊堆叠条，最大余数法取整且和为 100，空数据显示灰条"暂无反馈"。
4. **智能整理**：纯前端派生视图，三列（正/中/负）按原 y 排序、不旋转；整理态禁拖；新增/编辑自动入列或移列；再点恢复原布局；**不产生写库请求**。
5. **M4 验证**：AC-21~24 全过 + 情绪样例测试固化。

### M5 打磨与交付

1. 视觉走查：逐屏对照 `frame_*.txt` 与两张截图（未登录/空态/登录/发表/卡片墙/智能整理），修偏差。
2. 错误与边界：空态、500 字超限、XSS 样例、断网提示、会话过期重登。
3. 测试全量：后端 pytest（单测 + 集成 + WS 双客户端/双实例）、前端 Vitest；README 写清测试命令。
4. 压测：`scripts/loadtest.py`（asyncio + websockets，1,000 连接、持续 100 写/秒×5 分钟、突发 300 写/秒×10 秒）在参考机跑，P50/P95/P99、错误率、CPU/RSS 写入 `docs/OPERATIONS.md`，**未达标如实记录瓶颈**。
5. 运维脚本：`scripts/backup.sh`（mysqldump --single-transaction + gzip + 保留 7 份）、`restore.sh`、`reset_demo.sh`，并实测一次"备份 → 清空 → 恢复"。
6. 文档：`README.md`（一键启动、演示账号、功能与验收路径、测试命令）、`docs/ARCHITECTURE.md`、`docs/PROTOCOL.md`、`docs/OPERATIONS.md`（容量口径、压测结果、备份恢复、演进路线）。
7. 最终核对 AC-01~32 逐条打勾，git 提交。

---

## 3. 关键风险与对策

| 风险 | 对策 |
|---|---|
| Docker 拉镜像慢 / 拉不到 | 先用 `docker pull` 预拉并确认镜像源；compose 里固定镜像版本 |
| 本机 3306/6379/80 端口冲突 | MySQL/Redis 不暴露宿主端口；Nginx 用 `WEB_PORT=8088` 可改 |
| `--scale api=2` 时 Nginx 只认一个 IP | 启动时即用 `resolver 127.0.0.11 valid=10s` + 变量式 `proxy_pass`，M1 就验证 |
| 多实例下状态残留进程内存 | 代码评审红线：会话/在线/seq/opId/限流全部走 Redis，进程内只留 WS 连接表 |
| 富文本 XSS | 服务端白名单净化 + 前端渲染兜底；恶意 `<script>` 进测试用例 |
| 情绪规则准确率不达标 | 词典 + 否定/程度规则迭代，样例集固化；仍不达标就如实写准确率与失败样例 |
| 压测达不到 5.5 目标 | 先定位瓶颈（MySQL 提交 / JSON 序列化 / 广播扇出），能优化就优化；优化后在 OPERATIONS 如实写结论和扩展路径，不粉饰 |

---

## 4. 下一步（M1 开工顺序）

1. `git init` + 目录 + `.gitignore` + `.env.example`
2. `docker-compose.yml` + `deploy/nginx.conf` + 两个 Dockerfile + entrypoint
3. 后端：config / db / redis / models / alembic 初始迁移
4. 认证四个接口 + 登录限流 + 会话
5. seed（8 用户 + 10 卡片 + 头像资源）+ `/api/health`
6. 前端 Vite 占位页 + Nginx 静态托管
7. 起 compose 做 M1 冒烟（健康检查、注册登录、重启持久化、`--scale api=2`）
8. M1 pytest + git commit

### M1 完成记录（2026-12-16）

- **入口端口改为 `8088`**：本机 `8080` 已被 `nofx-trading` 容器占用，compose/README/PLAN 默认统一改为 `8088`（仍可用 `.env` 的 `WEB_PORT` 覆盖）。
- **镜像不装 curl**：构建时 Debian 源返回 502，健康检查改用 Python 标准库 `urllib`；`pip install` 偶发坏包，已加 `--retries 5 --timeout 60`。
- **验证结果**：
  - 4 服务健康（mysql / redis / api / nginx）；`/api/health` 返回 MySQL 3ms、Redis 7.4.9。
  - 迁移 + 种子：`users=8`、`cards=10`、`likes=31`；`scripts/reset_demo.sh` 可恢复。
  - 认证链路：注册 201 自动登录、`me` 200、重复注册 409、登出后 `me` 401、错误密码 401「账号密码错误！」、`remember=true` 带 `Max-Age=2592000`、未勾选不带 `Max-Age`；非法账号/短密码 400 具体提示；登录限流第 6 次 429。
  - `--scale api=2`：两实例并发 bootstrap 由 MySQL `GET_LOCK` 串行化，无重复种子；Nginx 12 次健康检查命中 7/5 次两实例（`resolver` 生效）。
  - 重启全部服务后：健康检查 200、演示账号可登录、数据仍为 8/10/31。
  - 测试：单测 15 passed（1 skipped），`RUN_INTEGRATION=1` 集成 16 passed。
- **遗留（M2+）**：前端目前仅为健康检查占位页；WS/presence/广播尚未实现；种子情绪标签为人工标注、`emotion_score=0`，待 M4 规则引擎接管。

### M2 完成记录（2026-12-16）

- **后端（`/api/cards`）**：
  - 读：`GET /api/cards`（`cards/total/updatedAt/likedCardIds`）、`GET /api/cards/{id}`；写（M2 阶段的 REST 写路径，集中在 `app/services/card_service.py`，M3 接 WS 时复用）：`POST /api/cards`、`PATCH /api/cards/{id}`、`POST /api/cards/{id}/move`、`POST /api/cards/{id}/like`。
  - 富文本：`app/services/richtext.py` 服务端 `HTMLParser` 白名单净化（`b/i/u/s/ul/ol/li/br`，别名归并、危险标签连内容丢弃、属性全丢、文本转义、错配平衡、`li` 隐式闭合），按去空白字符计 1–500 字。
  - 几何规则：`app/services/card_rules.py` 与前端 `lib/canvas.ts` 同算法——逻辑画布 1820×1010、卡片宽 300、`CARD_CHROME_HEIGHT=94`、每行 22、最多 10 行、CJK 字宽 1 / 其余 0.5；中心锚点钳制 `x∈[150,1670]`、`y∈[h/2,1010-h/2]`；旋转由 `sha256(id)` 定 -4°~4°。
  - 权限与一致性：未登录写 401；改/拖他人卡 403；点赞自己 403「不能给自己点赞」；点赞切换 + `likedCardIds` 按人返回；写限流 30 次/10 秒（Redis `rl:write:{userId}`）；每次成功写入更新 `wall:updated_at`（删除测试数据回退到 `MAX(updated_at)`）；行锁 `select ... for update`。
- **前端**：
  - `styles/tokens.css`、`base.css` 落设计 token；`WallView` 用 `fitViewport` 做 `contain` 等比缩放（1920×1080 与 1280×720 下逻辑位置一致）。
  - 组件：`SidebarNav`（在线占位=当前登录用户，>8 折叠 `+N` 并可看名单）、`TopInfo`（计数 + 云图标时间，快照/远端显示「已更新」，本端保存显示「已保存」）、`WallToolbar`（+ / 光标 / 小手，add 模式上方「发表建议」气泡）、`StickerCard`（三色情绪底、5 色确定性胶带、旋转、10 行折叠测量 + 展开/收起、选中「编辑」、自赞禁用、入场动画）、`AuthModal`、`ComposeModal`（contenteditable 6 格式 + `queryCommandState`、粘贴/拖入降级纯文本并截断到剩余字数、超额拦截并提示）、`ToastHost`。
  - 交互：`+` 后点空白弹发表弹窗（Esc/遮罩不产生卡片）；作者可编辑（按钮/双击）与在手工具下拖动（3px 阈值，松手才提交，失败回滚+toast）；点赞乐观更新与回滚，刷新后保持；未登录点赞/新增/编辑/拖动均弹登录框。
  - 单元测试：`canvas / content / sanitize / StickerCard / SidebarNav` 共 27 passed。
- **验证结果**：
  - 后端测试：`docker compose exec api pytest -q` 25 passed + 4 skipped；`RUN_INTEGRATION=1` 29 passed（新增 `tests/conftest.py` 跨用例释放 engine/redis 连接并清理失败残留的 `it*` 测试账号）。
  - 浏览器走查（本机 Chrome headless + CDP，临时脚本不提交）：注册→登录态→加号→空白点弹窗→Esc 不落卡→加粗/斜体/下划线发表（中心 (900,140) 与点击一致）→超 500 字被拦截并提示→给他人点赞+刷新保持+取消→编辑→双击→拖动（位置与指针位移一致且在 1280×720 同逻辑位置）→他人卡不可编辑/拖动（toast）→500 字长文 10 行折叠/展开/收起→退出登录；全程无页面报错，结果与 AC-06~12、AC-19~20 对应。
- **偏差与待办（M3+）**：
  - M2 写路径暂走 REST；M3 接入 `/ws` 后以 WS 为唯一写路径，REST 写接口保留兼容或降级为内部调试（在 `docs/PROTOCOL.md` 写明）。
  - 新建/编辑卡片暂按 `emotion=neutral, emotion_score=0` 存储（种子卡保留人工标签），M4 规则引擎接管后重算并联动底色；占比条与「智能整理」入口在 M4 实现。
  - 在线栏为 M2 占位（仅当前登录用户），真实 presence 在 M3 实现；极端情况下卡片被拖到顶部会与头部计数/时间浮层重叠（自由画布的预期行为，M5 视觉走查再决定是否收窄顶部钳制区）。

### M3 完成记录（2026-12-16）

- **后端（实时层）**：
  - `app/services/realtime.py`：Redis 共享状态——`wall:seq`（`INCR` 全局序号，与 epoch 同 pipeline 读取）、`wall:epoch`（启动/首连自动初始化，`seed --reset` 轮换）、`wall:events` / `wall:presence` 两个 Pub/Sub 通道、`presence:conn:{connId}`（TTL 30s，按 `userId` 去重）、在线列表计算、`build_snapshot`（**先读 epoch+seq 再查库**，保证快照与事件流对齐）。
  - `app/ws/hub.py`：每实例一个 `Hub`——本地连接表（每连接有序队列 + 快照前缓冲）、订阅端消费 `wall:events` 扇出所有本地连接、消费 `wall:presence` 重算并广播 `presence.updated`、5s 兜底对账（覆盖实例崩溃后 TTL 过期）。
  - `app/ws/router.py`：`/ws` 端点——Origin 白名单校验（非法 403/4403）、Cookie 会话识别（游客可连只读）、首帧 `sync.snapshot`、`sync.request` 快照对齐、应用层心跳（15s ping / 60s 无 pong 以 4001 断开）、断连清理 presence。
  - `app/ws/ops.py`：写路径——会话二次校验（他处登出即失效）、`opId` 幂等（`op:{userId}:{opId}`，`SET NX EX 600`，重放同 ack/error）、复用 `card_service` 事务/权限/校验/限流、成功后分配 seq 并 `PUBLISH wall:events`、向发起连接回 `op.ack` / `op.error`。
  - REST 写接口保留为兼容/调试路径，与 WS 共用 `card_service` 并同样广播事件（`opId: null`）；`docs/PROTOCOL.md` 记录完整协议。
- **前端（实时客户端）**：
  - `lib/realtime.ts`：`WallSocket`（断线指数退避 0.5→1→2→4→5s + ≤20% 抖动、心跳应答、45s 静默看门狗、op 请求/ack/error 关联、`requestSnapshot`）、`checkSeq`（seq/epoch 连续性判定）、`newOpId`、presence 映射。
  - `stores/wall.ts` 改为 WS 快照 + 广播驱动：乐观点赞/回滚、`opId` 本地标记（本端「已保存」/远端「已更新」）、`card.created/updated/moved/like` 幂等合并（按 `updatedAt` 较新覆盖）、跳号/epoch 变化时暂停事件并 `sync.request` 重放队列、在线列表；登录/注册/登出触发重连换新快照。
  - `TopInfo` 显示连接状态（「连接已断开，正在重连…」/「连接中…」，游客也显示）；`SidebarNav` 接真实 presence；新卡片入场动画覆盖远端广播。
  - 单元测试：新增 `realtime.spec.ts`（退避阶梯/抖动、seq 判定、presence 映射、URL、opId），前端共 37 passed。
- **验证结果**：
  - 后端测试：`docker compose exec api pytest -q` 28 passed + 9 skipped；`RUN_INTEGRATION=1` **37 passed**（新增 `test_ws_unit.py` 3 项、`test_realtime_integration.py` 5 项：双 Hub 模拟双实例跨 Redis 广播、opId 幂等重放、越权/校验/自赞/会话失效、点赞切换与 `likedCardIds`、写限流、presence 去重/离开/TTL 兜底对账、重连快照补齐、心跳 ping 与 60s 超时关闭）。
  - 真实协议冒烟（api 容器内 `websockets` 客户端直连）：非法 Origin 握手 403；游客快照与写拒绝；登录 Cookie 连接快照含自己、`presence.updated`、创建 ack/广播回显/幂等重放/`sync.request`/自赞 403 全部符合协议。
  - 双浏览器 + `--scale api=2`（本机 Chrome headless ×2 独立 profile + CDP，临时脚本不提交；两个客户端分别落在 `api-1`/`api-2`，由容器日志确认）：
    - AC-13：A 新增卡片，B 无刷新看到新卡与计数 11（浏览器 DOM 轮询 ~130–160ms，含自动化轮询间隔）；A 右上「已保存」、B「已更新」。
    - AC-14：A 小手拖动自己卡片 140×70px，拖动中 B 位置不变（不抖动），松手后 B 精确同步 140/70 且服务端坐标更新。
    - AC-15：A 编辑内容 B 即时看到新文字；A 点赞 B 的卡、B 点赞 A 的新卡，双方赞数与 `likedCardIds` 同步。
    - AC-16：B 离开页面后 A 在线栏立即移除 B，B 回来（会话 Cookie 恢复登录）重新出现；同一用户多标签去重由单测覆盖。
    - AC-17：B 浏览器离线后停止其所在实例，显示「连接已断开，正在重连…」；离线期间 B 提交被拒 toast 且未落库；恢复后自动重连收到快照，补上 A 期间新增的卡片、无重复卡片、无离线草稿。
    - AC-18 / AC-30：停止 B 所连实例后，B 经 Nginx 自动切换到存活实例并补齐数据（业务不中断）；两浏览器刷新前后 13 张卡片位置/旋转/class 完全一致；`docker restart` 全部容器后数据完整、双方自动恢复在线。
  - 全程无页面异常与 `console.error`。
- **偏差与说明（M4+）**：
  - 协议在 SPEC 基础上增加了 `op.ack`（发起连接专用，`result` 与广播事件同构）、`sync.request`（客户端跳号/epoch 变化时对齐）、`error`（未知消息）以及事件上的 `epoch/opId/actorId` 字段，均在 `docs/PROTOCOL.md` 写明。
  - 浏览器离线模拟用 CDP `Network.emulateNetworkConditions`；`--scale api=2` 仅用于多实例验收，日常默认仍为 1 个 api 实例。
  - 实例被强杀时其连接残留的 presence key 依赖 TTL 30s 自然过期 + 5s 兜底对账移除（正常断开/切换为即时移除）。
  - 卡片新建/编辑仍按 `emotion=neutral` 入库，情绪引擎与底色联动、占比条、智能整理在 M4 完成。

### M4 完成记录（2026-12-16）

- **情绪规则引擎（`backend/app/emotion/`）**：
  - `lexicon.py`：独立可维护词典（正面 / 负面词及权重、否定词、程度副词与降权词、转折标记、语气系数）；`classifier.py`：`RuleBasedEmotionClassifier` + `EmotionClassifier` Protocol + `classify_text(text, classifier?)`；`config.py` 新增 `emotion_threshold=0.5`（`EMOTION_THRESHOLD` 可覆盖）。
  - 规则：最长匹配词典、情感词前 3 字否定窗口（奇数翻转并 ×0.7、偶数抵消，屏蔽「特别/不少/不错/不断/不过/不仅/不但」等非否定复合词）、程度副词（取紧邻情感词者，含「有点/有些/稍微」降权）、感叹号/波浪号放大得分绝对值、转折分句权重（前句 0.8、末句 1.2；「不但」不切分）、NFKC 归一化；无情感词/纯表情/纯符号 → neutral、0 分；全程纯 Python 无网络，单条耗时 < 1ms。
  - 写入接入：`card_service.create_card/update_card` 调 `classify_text` 并入库 `emotion` + `emotion_score`（编辑翻转写 `card_emotion_changed` 日志）；`seed.py` 保留人工校对标签、启动时预计算 `emotion_score`（与规则不一致会告警），`seed --reset` 重算，测试断言 10 条种子全部一致。
  - 样例集固化：`backend/tests/data/emotion_samples.json` 共 49 条（正/负/中、否定、「但/不过」转折、感叹/波浪号、纯表情、纯符号），当前 100% 命中，单测门槛 ≥90%。
- **前端情绪展示**：
  - `lib/emotion.ts`：`computeEmotionShares`（最大余数法，和恒 100；同余数按 正面→中性→负面 稳定取整；空数据全 0）、`organizeLayout` 纯函数（列中心 578/910/1242，列宽 300、间距 32，按原始 y 升序、24px 堆叠、旋转 0）。
  - `EmotionRatioBar.vue`：顶部居中 440×24 胶囊堆叠条，三段 `#48D06A/#B7B9C1/#FF5C7A`；宽度过渡 280ms；段宽不足 68px 时省略段内文字但保留 tooltip「正面 40%（4 条）」；空态灰条 +「暂无反馈」。`TopInfo` 计数保持原位，Toast 从 top 83 下移到 100 避免遮挡占比条文字。
  - `StickerCard.vue`：新增 `layout` 覆盖属性（整理态派生坐标/旋转 0），选中态显示右上角情绪标签（自己选中的「编辑」按钮左移至 right 70px 避让），卡片底色过渡 240ms 保留。
  - `WallToolbar.vue`：新增 164×60 黑色胶囊「智能整理」（`sparkle` 图标），激活态变主色蓝 +「恢复布局」（`restore` 图标），`aria-pressed`；`AppIcon` 增加 `restore`。
  - `WallView.vue`：`organized` 本地派生状态（不持久化，切登录/刷新不影响）；整理态禁拖（小手按钮与 `H` 键 toast 提示，`onCardPointerDown` 直接忽略）；新增/编辑后 `revealOrganizeCard` 自动把目标卡滚到可见区；列总高超画布时滚轮平移 `.cards-layer`（`organizeScroll`，离开整理时归零，`organizeMaxScroll` 随布局收敛）；点击「恢复布局」只清派生状态，卡片回到原始 x/y/rotation。
- **验证结果**：
  - 后端测试：`docker compose exec -e RUN_INTEGRATION=1 api pytest -q` → **49 passed**（新增 `test_emotion.py` 10 项：样例集形状、准确率 ≥90% 且当前 100%、种子标签一致、否定翻转与降权、程度、转折、语气/纯表情、阈值可配置、协议可替换、延迟 <20ms；`test_emotion_integration.py` 2 项：种子卡片标签+分数、创建/编辑/中性三态分数入库与快照一致）。
  - 前端：`npm test` **54 passed**（新增 `emotion.spec.ts` 8 项含分布属性校验、`EmotionRatioBar.spec.ts` 4 项、`WallToolbar.spec.ts` 3 项、`StickerCard.spec.ts` 扩展至 6 项）；`npm run build` 通过。
  - 浏览器走查（Chrome headless + CDP，1920×1080，临时脚本 `.tmp_e2e/m4.mjs` 不提交）：AC-22 三色底计算值 `rgb(225,252,228)/(242,243,247)/(255,233,238)` 全部匹配；AC-23 初始 40/30/30、三等分与空态均正确、像素宽度与百分比一致、tooltip 含条数、无数据时灰条「暂无反馈」+ 计数 0 + 空态提示；AC-24 进入整理三列渲染逻辑中心精确 578/910/1242、旋转 0、列内按原始 y 排序且相邻间距实测均 24.00px、切换整理前后 WS 写帧为 0 且 `updatedAt` 不变、服务端坐标未改、小手/H 被拦截并 toast；整理态点赞可用；新增正面卡进入正列、占比条 46/27/27、底部溢出列可滚轮滚动（translateY 116px）看到最后一张；编辑翻转为负面后卡片过渡移到负列（x=1242、底色 `rgb(255,233,238)`、标签「负面」）、占比条 37/27/36 和为 100；取消整理后 10 张种子卡 x/y/旋转与整理前逐项完全一致，新卡回到创建点坐标，刷新后仍为原始布局且按钮恢复「智能整理」；全程无 console/page 错误。
- **偏差与说明（M5+）**：
  - 整理态列高超过 1010 逻辑画布时（如某列挤入第 5 张长卡）不改变 300 列宽与 24 间距，改为在整理视图内滚轮纵向平移列，并自动把新增/编辑后的卡片滚入可见范围；此交互为规范外的可用性补充，已在 README 说明。
  - 词典为人工整理的中文通用职场反馈词汇 + 本次样例集调优所得，当前样例集 100%，对反讽/隐喻/网络新词仍可能误判（规则引擎固有限制）；`EmotionClassifier` 协议保留替换为模型/LLM 的接口。
  - 种子 10 条卡片当前情绪分布为 正面 4 / 中性 3 / 负面 3（设计稿 8 条 + 2 条补充样例），占比条初始显示 40% / 30% / 30%。
  - 整理态为本地派生视图：不同浏览器可各自处于不同视图，互不影响；刷新或重进页面回到原始布局。


### M5 完成记录（2026-12-16）

- **交互打磨**：
  - 选中卡片临时置顶：`.sticker.selected { z-index: 15 }`（拖拽仍 20，卡片层整体 10 低于头部/工具栏 30）；取消选中或改选其他卡片后回到 `auto`（DOM 原序），不持久化、不影响坐标与数据；组件测试补断言（提交 `9618173`）。
  - 会话过期统一处理：`lib/realtime.ts` 新增 `isSessionExpiredError`（`RealtimeError.code === 'UNAUTHENTICATED'`）；`WallView.handleWriteError` 统一处理拖动/提交/点赞失败——toast「登录已失效，请重新登录」→ `auth.restore()` 清空本地身份（watch 触发 WS 以游客重连）→ 打开登录框，乐观更新已在 store 中回滚；若正在发表弹窗内，登录层加 `.above-compose`（`.modal-layer` z-index 70）盖在 compose 之上，草稿保留，重登后可直接再次提交。
  - 空态（清空数据：计数 0、占比条灰条「暂无反馈」、页面空态提示）、500 字上限、XSS 样例沿用既有单测与走查复核；断网/重连提示沿用 M3。
- **浏览器走查**（Chrome headless + CDP，`.tmp_e2e/m5.mjs`，不提交）：UI 登录 → 清 Redis 会话后点赞触发过期（toast + 回滚 + 登录框，重登恢复点赞）→ 发表弹窗内过期（登录层盖在草稿上、草稿保留、重登后重提成功、计数 +1）→ 选中 z-index 15/取消恢复 auto → 智能整理视图截图 → 1280×720 contain 布局（画布贴合视口、工具栏完整、无横向滚动、选中有效）→ 清空数据空态（无卡片/empty-hint/灰条）→ `reset_demo` 恢复 10 卡三色底；全程无 console/page 错误。截图存 `.tmp_shots/`（不提交）。期间发现 nginx 镜像仍是旧前端构建（缺 M5 改动），已用最新前端重建后走查全过。
- **运维脚本**：`scripts/backup.sh`（`mysqldump --single-transaction` + `gzip -9` + gzip/`Dump completed` 校验 + 原子改名 + 默认保留 7 份）、`scripts/restore.sh`（校验 → DROP/CREATE 库 → 导入 → `redis-cli FLUSHDB` → `docker compose restart api` → 轮询 `/api/health`）；`.gitignore` 增加 `backups/`。实测：恢复前 8 users / 10 cards / 31 likes，三表行内容 MD5 `dc18a0fe597ceed33bddd895009c1e2e` → 清空 0/0/0 → `restore.sh` 恢复后行数与 MD5 完全一致、health 恢复 ok；补历史归档验证只保留最新 7 份。
- **压测（`scripts/loadtest.py` 重写 + 实测）**：
  - 脚本：160 认证写者（各自注册 `lt*` 账号，独立限流桶）+ 20 observer + 820 游客、默认 `--shards 5` 多进程分片、文件屏障同步起跑、预热静默后清零计数、停发后等 ack + 等广播静默再落统计；指标含 ack 延迟、e2e 广播延迟、dispatch lag、fanout 覆盖率（全局期望 = 成功 op × 游客数）、docker stats CPU/RSS；修复分片 fanout 期望算法、用 `close_transport()` 收尾避免服务端过载时关闭握手挂起；JSON 输出（`_raw` 合并全局分位）。
  - 服务端优化：事件实例内只序列化一次并原样扇出（`encode_event`/`broadcast_raw`/`send_text`）；排查出建连风暴时 160 次全量 `presence.updated` 广播淹没客户端队列，新增 0.2s 去抖合并（`ws_presence_debounce`，`Hub._presence_loop`）；uvicorn 支持容器内多 worker（`API_WORKERS`），DB 池可配（`DB_POOL_SIZE`/`DB_MAX_OVERFLOW`）并把 MySQL 提到 `--max-connections=500`（修复 8 worker × 30 连接超默认 151 导致建连 1011 失败）；新增 `test_ws_unit` 2 项（presence 合并、紧凑编码），后端共 51 passed。
  - 正式实测（2026-12-16，宿主 Windows 11 16 逻辑核 / 31.8GiB，Docker Desktop 15.5GiB；2 api 实例 × 4 worker，压测端同机 5 分片）：1,000 连接 0 连接错误（建连+预热 15.9s）；sustained 100/s×300s = 30,000/30,000（0 失败），ack P50 3,472ms / P95 14,737ms / P99 19,340ms，e2e P50 3,070ms / P95 14,335ms / P99 18,935ms；burst 300/s×10s = 3,000/3,000（0 失败），ack P95 21,312ms / P99 22,634ms；游客 fanout 27,060,000 / 27,060,000 = **100%**（observer 660,000 帧）；容器：api CPU 均值 284.4%/288.2%、峰值 399.8%/398.2%，nginx 192.8%/251.0%，mysql 95.2%/160.9%，redis 15.1%/63.0%；RSS 峰值 api 944MiB、mysql 686MiB，5 分钟无爬升。
  - 对照 5.5：连接数、错误率（<0.1% / <1%）、不丢帧达标；**服务端处理 P95<100ms、广播扇出 P95<100ms、同区域端到端 P95<500ms 均未达标**；5,000 卡快照未专项验证。瓶颈定位为广播扇出 CPU（100 写/秒 × 1,000 连接 = 10 万帧/秒，Python 事件循环逐连接 `send_text`，8 进程 ~8–10 万帧/秒上限），非 MySQL/Redis/内存/Nginx 雪崩；同机压测偏保守，参考机规格（4C8G）与本次环境差异及详细数据、优化路线写入 `docs/OPERATIONS.md` §5。
- **文档与交付**：
  - 新建 `docs/ARCHITECTURE.md`、`docs/OPERATIONS.md`；更新 `README.md`（M5 状态、运维/压测命令、截图交互说明、测试命令与基线 51/55、文档索引）、`docs/PLAN.md`、`docs/SPEC.md`（AC-01~32 逐条勾选，标注压测差距）；`.env.example` 增 `API_WORKERS`/`DB_POOL_SIZE`/`DB_MAX_OVERFLOW`/`EMOTION_THRESHOLD`；新增 `.gitattributes` 固定 `.sh/.py/.yml` 为 LF（避免 Windows 检出 CRLF 导致容器入口脚本不可执行）。
  - 最终回归：后端 `docker compose exec -e RUN_INTEGRATION=1 api pytest -q` → **51 passed**；前端 `npm test` → **55 passed**、`npm run build` 成功；镜像全部重建（api/nginx）；数据恢复默认演示态（8/10/31），api 缩回 1 实例 × 1 worker，全部容器 healthy。
- **偏差与遗留**：
  - 正式压测在 16 逻辑核宿主上以 2×4 worker 执行（超出 4C8G 假设），且压测端与 Docker 同机；结果反映栈的真实瓶颈方向，但绝对值不等价于 4C8G 参考机；5.5 的延迟 SLO 未达成，差距与优化路线已如实记录，未粉饰。
  - 压测/走查会写入大量临时账号与卡片，结束后已 `reset_demo.sh`；后续压测同样需先重置、后清理。
  - 延迟 SLO 优化（压测分离、事件载荷瘦身/按需订阅、合并发送与慢消费者背压、更多实例/worker、替换扇出实现）与 5,000 卡快照验证列为后续演进项（`OPERATIONS.md` §5.8）。

### 交付后增量加固（2026-12-16 晚）

M5 验收通过后继续追加的一轮低风险加固（按提交拆分）：

- `ad81e15` **5,000 卡快照基准**：新增 `scripts/bench_snapshot.py`（直写 5,000 条 `bench-*` 卡片 → 经 Nginx 计时 `GET /api/cards` 20 次 → 自动清理）。实测游客 P95 **285.4ms**、登录 P95 **304.0ms**（未压缩响应 3.30MB，目标 <1s）。试验 `cards(created_at, id)` 复合索引在 5,000 行下无显著收益，不引入迁移；补齐了 §5.5 中此前"未验证"的快照指标（`OPERATIONS.md` §5.9）。
- `e8405a3` **WS 背压与帧上限**：`Connection` 出站队列/快照前 buffer 设上限（`WS_OUTBOX_MAX`，默认 4096 帧），超限标记 `overflowed` 并由 writer 以 `1013` 关闭慢连接（客户端重连快照恢复，防积压无界）；uvicorn 增加 `--ws-max-size`（`WS_MAX_SIZE`，默认 64KB），已用 70KB 入站帧实测返回 `1009`；新增 2 项单测（队列溢出 / 快照前 buffer 溢出）覆盖 1013 路径。
- `ecf7dc1` **安全响应头**：Nginx 增加 `Content-Security-Policy`（同源脚本/图片/接口，`connect-src 'self' ws: wss:`，样式 `'unsafe-inline'`）与 `Permissions-Policy`；重建后完整浏览器走查通过、无 CSP/console 错误。
- `34fcaa6` **前端可访问性**：`prefers-reduced-motion` 关闭动画/过渡；toast 错误项 `role=alert`、其余 `role=status`；登录框打开自动聚焦账号、编辑/发表框关闭后把焦点归还触发元素；弹窗标题/aria-label 随 create/edit 模式变化；新增 `ToastHost.spec.ts`。
- `bcb2856` **一键回归**：`scripts/verify.sh` 串联后端容器内 pytest、前端 Vitest 与构建。
- 回归结果：后端 `RUN_INTEGRATION=1 pytest -q` → **53 passed**；前端 `npm test` → **56 passed**，`npm run build` 通过；完整浏览器走查（会话过期/草稿保留/选中置顶/1280×720/空态/恢复演示数据，无 console 错误）通过；演示数据恢复 8 用户 / 10 卡 / 31 赞，容器恢复默认 1 api × 1 worker。

### 交付后增量加固（二，2026-12-17）

继续按"低风险、可验证、分提交"推进的完善项：

- `30a1d37` **卡片键盘无障碍**：`StickerCard` 根元素改为可聚焦的 `role="article" + tabindex="0" + aria-label`（作者 / 内容摘要 / 选中态）；`Enter` 选中、自己的已选卡片再按 `Enter` 进入编辑、`Space` 选中（阻止页面滚动）、`Esc` 沿用全局取消选中；内部按钮的按键不冒泡触发卡片选中。新增 `:focus-visible` 高亮与 2 项组件测试（前端共 58 项）；Chrome 实测 Tab 聚焦、Enter/Space/Esc 行为正常、无 console 错误。
- `86c1007` **API 缓存与追踪加固**：`/api/` 响应（静态资源除外）统一加 `Cache-Control: no-store`，避免含 `likedByMe` / 会话信息的响应被浏览器或中间缓存存储；集成测试断言 `no-store` 与 `X-Request-Id`。
- `b2f63ce` **Nginx 健康检查**：compose 为 nginx 增加基于 `GET /healthz` 的健康检查，`docker compose ps` 四个服务均为 healthy；`OPERATIONS.md` 同步。
- `5e90140` **CI**：新增 `.github/workflows/ci.yml`——后端 job 启动 compose 的 mysql/redis/api 并等待 `/api/health` 后在容器内跑 `RUN_INTEGRATION=1 pytest`，前端 job 用 Node 22 `npm ci` + `npm test` + `npm run build`，与 `scripts/verify.sh` 等价。
- 排查记录：曾为 `likes.user_id` 添加显式索引迁移，验证时发现 InnoDB 外键 `likes_ibfk_2` 已自动创建 `user_id` 索引（`EXPLAIN` 命中 `Using index`），为避免冗余索引已回滚迁移并恢复 `0001_initial` 单迁移基线。
- 回归：`sh scripts/verify.sh` → 后端 **53 passed**、前端 **58 passed** + 构建通过；Chrome 走查（`m5.mjs` 与卡片键盘检查）全部通过、无 console 错误；演示数据 8 用户 / 10 卡 / 31 赞，容器默认 1 api × 1 worker，全部 healthy。

### 交付后增量加固（三，2026-12-17）：头像上传与昵称

- `af1adb8` **后端资料能力**：
  - 新增 `services/avatar_service.py`：种子头像（`static/avatars/<hash>.png`，`avatar_value` 无扩展名）与用户上传（`static/uploads/avatars/<uuid>.<ext>`，`avatar_value` 含 `.`）统一经 `avatar_url()` 生成 URL；`sniff_image_extension` 按魔数识别 PNG/JPEG/WebP（拒绝 SVG）；原子写入；`delete_uploaded_avatar` 仅删上传目录内文件；`clear_uploaded_avatars` 供重置演示数据清理。
  - 新增接口：`PATCH /api/auth/profile {nickname}`（trim 后 1–20 字）、`POST /api/auth/avatar`（multipart `file`，读取 `AVATAR_MAX_BYTES+1`，默认 2MB，超限 413 `FILE_TOO_LARGE`，非法 400 `VALIDATION`）、`DELETE /api/auth/avatar`（重置为字母头像 `str(user.id % 6)`）；均需登录并返回 `{user}`，仅在实际变更时广播。新增依赖 `python-multipart==0.0.20`、配置 `AVATAR_MAX_BYTES`。
  - 实时传播：新事件 `user.updated {userId, nickname, avatar, seq, epoch, actorId}`；`realtime.refresh_user_presence` 重写该用户所有 `presence:conn:*` 的昵称/头像（保留 TTL）并触发 `wall:presence`；`Hub.apply_user_update` 在订阅循环刷新本实例连接缓存的用户信息（新增单测验证后续 `card.create` ack 的 author 为新昵称）。
  - 存储与网关：compose 增加命名卷 `avatar_uploads:/app/app/static/uploads`；Nginx `client_max_body_size 3m`、CSP `img-src` 增加 `blob:` 以支持前端本地预览；`.gitignore`/`.dockerignore` 忽略 `backend/app/static/uploads/`；`seed --reset` 清理上传目录。
  - 测试：`test_profile_nickname_and_avatar_lifecycle`（未登录 401、昵称 trim/校验、presence 刷新且保留 TTL、SVG/伪 PNG 拒绝、上传可访问、替换后旧文件 404、重置与旧文件删除）与 `test_avatar_upload_size_limit`（monkeypatch 64B → 413）；`test_ws_unit` 增 Hub 用户缓存刷新用例；后端 **56 passed**。
- `631f8d0` **前端资料交互**：
  - `api/http.ts` 支持 `DELETE` 与 `FormData`；`api/auth.ts`、`stores/auth.ts` 增注册昵称与 `updateProfile/uploadAvatar/resetAvatar`；注册弹窗新增选填昵称（默认同账号）。
  - 新增 `ProfileModal.vue`：改昵称（1–20 字）、选图（类型/大小前置校验、blob 预览、卸载释放）、恢复默认头像、保存（先传头像再改昵称）、401 回落登录；`SidebarNav` 账户菜单新增「编辑资料」；`WallView` 接入弹窗管理、Esc/快捷键拦截与过期回落。
  - 同步：`stores/wall.ts` 新增 `applyUserProfile` 并处理 `user.updated`（更新缓存卡片 author、在线名单与 `auth.user`）；新增 `ProfileModal.spec.ts` 3 项与 `wall.spec.ts` 资料同步用例，`SidebarNav.spec.ts` 增菜单项用例；前端 **63 passed** + `npm run build` 通过。
  - 浏览器 E2E（`.tmp_e2e/profile.mjs`，不提交）：两个 Chrome 页面验证上传/预览/保存后游客页实时看到新昵称与头像、重载持久、重置后旧文件 404、注册带昵称；`ws_profile_probe.py` 验证 WS 缓存用户刷新后回包作者为新昵称；全程无 console 错误。
- `9263625` **备份恢复纳入上传头像**：`backup.sh` 追加 `wishingwall-uploads-<STAMP>.tar.gz` 并分别按 `BACKUP_KEEP` 轮转；`restore.sh` 按 SQL 归档同名时间戳配对恢复（缺失仅告警保留现状）；实测备份→删除→恢复往返成功（`restored uploads from ...`、`restore ok`、计数 8/10/31）。
- 文档同步：README / SPEC / PROTOCOL / ARCHITECTURE / OPERATIONS / PLAN 与 `.workbuddy/memory` 记录新接口、`user.updated`、共享卷、`AVATAR_MAX_BYTES` 与测试基线（56 / 63）。
- 回归：`sh scripts/verify.sh`、`reset_demo.sh` 后 `m5.mjs` 走查，数据恢复 8/10/31、上传目录清空、容器 1 api × 1 worker 全部 healthy。

### 交付后修复（2026-12-17）：卡片不再被左侧在线栏遮挡

- **现象**：卡片可被点击创建或拖动到画布最左缘（中心 x 最小 150、左边缘 0），而 72px 宽的在线成员栏以 `z-index:30` 浮在卡片层（`z-index:10`）之上，导致卡片左侧内容被侧栏盖住。
- **修复**：前后端几何规则同步引入左侧安全区——`SIDEBAR_WIDTH=72`、`CARD_EDGE_MARGIN=12`（覆盖卡片 ±4° 旋转的最大约 11px 外扩），`clampCardPosition` / `clamp_card_position` 的最小中心 x 由 150 改为 `72+12+150=234`；更新对应单测与集成测试断言。新增数据迁移 `0002_sidebar_clamp`：把历史上 `x < 234` 的卡片一次性归一到 234，其余坐标不变。
- **验证**：后端 `RUN_INTEGRATION=1 pytest -q` → 56 passed；前端 `npm test` → 63 passed + `npm run build` 通过；Chrome E2E 验证在最左可点区域新建卡片与把卡片拖到最左后，卡片左边缘均在侧栏右侧且无覆盖；`reset_demo.sh` 后演示数据 8/10/31。

### 交付后增量加固（四，2026-12-17）：情绪词典补齐（HowNet / 大连理工词表对照）

- **外部词表对照**：拉取 cnsenti 仓库自带的 HowNet 正/负词表（6506 / 11068 条）与大连理工情感词表（好+乐 13032、哀+怒+惧+恶+惊 14339），用 jieba 词频表排序候选项。结论：外部词表覆盖广但噪声大（如 HowNet 把「进行 / 经济 / 具体」列为正面、把「突然 / 强烈」列为负面），不能整表导入；当前词典 96 正 / 117 负中仅 74 / 76 与外部词表重合，自研的职场词（倒挂 / 自证清白 / 形式主义 / 加班 / 排队 / 效率低 等）是外部词表没有的，必须保留。
- **Dev 集评测**：新增 109 条职场反馈 dev 句（38 正 / 47 负 / 24 中，含转折、否定与网络用语场景；临时脚本不入库）；补齐前 72/109 = 66.1%，暴露的典型问题：
  - 漏词：人性化 / 用心 / 周到 / 热情 / 干净 / 及时 / 清晰明了 / 爽 / 给力 / 离谱 / 折腾 / 闪退 / 卡顿 / 一刀切 / 傲慢 / 无视 / 缩水 / 加码 / 下头 / 破防 等；
  - 字面误伤：「热情」里的「热」被当负面、「负责人」里的「负责」把中性通知判成正面、「说好的」里的「好」把负面判成正面、「不难解决」中的「不」被「难」和「解决」重复消费导致接近 0 分。
- **补齐方案（词表为主，最小规则修补）**：
  - `lexicon.py`：正面 96 → **149**、负面 117 → **185**（按 1–4 字词、形容词/动词/成语为主人工筛选；新增「不舒服 / 不靠谱 / 不稳定 / 不友好 / 不专业…」显式否定复合词、「没有出现故障 / 未出现故障 / 无故障」等常见短语、少量网络用语如绝绝子 / yyds / 太顶 / 踩雷 / 破防 / 下头，多字词靠最长匹配优先生效）；新增 `NEUTRAL_COMPOUNDS` 11 项（负责人 / 说好的 / 好像 / 好多 / 只好 / 正好 / 刚好 / 好不容易 / 不好意思 等）。
  - `classifier.py`：打分前将 `NEUTRAL_COMPOUNDS` 替换为占位符；否定/程度窗口起点限制为 `max(上一个情感词结尾, index-3)`，避免已消费的否定泄漏到下一个词；规则条数不变，仍纯 Python、无网络。
- **验证**：109 条 dev 集 66.1% → **99.1%**（剩余 1 条为长距离否定「并没有想象中那么好」，属规则限制，留待后续规则升级）；`emotion_samples.json` v2 扩至 **91 条**（新增 42 条词典补齐、复合词、转折与网络用语回归样例）当前 100%；新增单测 `test_neutral_compounds_are_masked`、`test_longest_match_and_negation_boundary`，后端 **58 passed**；种子 10 卡标签与引擎全部一致。
- **保留限制**：长距离否定（否定词距情感词超过 3 字且中间无标点）、反讽/隐喻仍可能误判；下一步可升级规则窗口或按第 2 步接入 ONNX 小模型（`EmotionClassifier` 协议不变）。

### 交付后增量加固（五，2026-12-17）：默认情绪引擎切换为“纯小模型”（字符 n-gram 线性模型）

- **决策背景**：情绪分类试点（`.tmp_eval/pilot/`）对比规则 vs 字符 n-gram 轻量模型 vs 路线 A（冻结 `bge-small-zh-v1.5` 句向量 + 线性头）。独立手写 `test_v4_360` 上：规则 48.9%、字符 n-gram v3 **75.0%**、bge CLS/mean 70.0%/71.7%、TF-IDF+bge 拼接 79.2%（需额外 23MB 量化模型 + onnxruntime）、概率平均 76.7%。用户确认采用**纯小模型（v3）接入生产**：不做 bge 拼接、不设规则兜底，规则仅保留 `EMOTION_ENGINE=rule` 应急回退。
- **模型导出与可复现**：`scripts/emotion/export_model.py`（训练时需 scikit-learn）+ `scripts/emotion/data/`（`train_all_v3.json` 5000 条、`test_v4_360.json` 360 条、`fresh_holdout_180.json`、`blind_300.json`，标签均为 LLM 撰写待人工复核）。重训 `TfidfVectorizer(analyzer=char, ngram_range=(1,4), min_df=2, sublinear_tf=True, norm=l2) + LogisticRegression(C=10)` 并导出 `backend/app/emotion/data/emotion_linear_v3.bin.gz`（232.6 KiB：magic + JSON header + 22,918 项词表 + float32 idf + 3×22,918 coef）；脚本逐条校验运行时推理与 sklearn 一致（label 0 分歧、概率最大差 3.2e-8）并断言独立测试集 75.0%。*（该 v3 模型随后被下方"加固（六）"的 v4 取代。）*
- **运行时纯标准库推理**：新增 `backend/app/emotion/linear.py` 的 `LinearEmotionClassifier`（复刻 sklearn 小写 + `\s\s+` 空白压缩 + 1–4gram 计数 + `1+ln(tf)`×idf + L2 + softmax；空/纯空白 → `neutral, 0`；`score = P(positive) − P(negative)`）；容器实测加载约 0.49 s/worker、短句 0.038 ms、500 字约 0.6 ms，无 numpy / scikit-learn 依赖。
- **引擎装配**：`app/emotion/__init__.py` 提供缓存工厂 `get_classifier(engine=None)` / `classify_text`：`config.emotion_engine` 默认 `model`，`EMOTION_ENGINE=rule` 回退 `RuleBasedEmotionClassifier`；`classifier.py` 顶层不再 import `app.config`（延迟到规则实例构造），emotion 包可离线导入；compose 与 `.env.example` 增 `EMOTION_ENGINE`。
- **种子数据与测试**：`seed.py` 演示卡片不再调用分类器，改为人工策展标签 + 固定占位分（+1 / 0 / −1；模型对 80–120 字种子长文案仅 4/10 一致）；`test_emotion.py` 规则用例保留在规则实例上并新增 9 项（模型拟合样例 100%、默认引擎与缓存、18 条 sklearn parity、空/符号边界、score 符号/确定性、模型延迟、种子固定分）；`emotion_integration`、`cards_integration` 的文本与 score 断言适配新语义（“测试”→“会议室在五楼”）。
- **文档**：README / SPEC（D9、emotion_score、§6.1、AC-21、roadmap）/ ARCHITECTURE（§4.5、目录、测试）/ OPERATIONS（1.2 环境变量、1.4 模型运维）/ `.env.example` / `docker-compose.yml` 同步。
- **验证**：后端 `docker compose exec -e RUN_INTEGRATION=1 api pytest -q` → **69 passed**（重建镜像后连续 3 次）；端到端（Nginx → API）：seed 10 卡为 ±1/0 固定分，新用户创建“新报销系统太方便了…”→ positive 0.8777，编辑“流程太繁琐了…”→ negative −0.8104，改中性 → neutral −0.0113，改“说是优化了流程，可我没觉得省了什么步骤”→ negative −0.7867；`EMOTION_ENGINE=rule` 时“这个新系统不难用”规则给 positive 0.63；`reset_demo.sh` 恢复演示数据 8/10/31，容器 1 api × 1 worker healthy。
- **已知局限**：模型训练于 ≤32 字短句，80 字以上长文本 / 多主题权衡弱；极短未登录词输出低置信（如“测试”→ positive 0.37、score 0.027；未设低置信死区，实测会进一步降低 test_v4 准确率）；否定+正面 37.5%、转折 50%、反讽 56% 仍弱；训练/测试标签待人工复核，未用真实语料重训。

### 交付后增量加固（六，2026-12-17）：v4 修复线上短输入误判

- **问题**：v3 上线后用户截图反馈「公司不当人啊！」被判正面、「hi」被判正面、重复「字」串被判负面、正常短评「太棒了」被反讽语料带偏。逐片段诊断根因：句子仅有 1–7 个命中片段，模型靠话题/字母噪声投票——`！` 在训练语料 133 正 / 19 负被学成强正面信号，`公司` 整体偏正，`i` 仅来自 `nice`（4 条全正），`字` 仅来自 `签字`（9 条中 8 负）；而 `当人`/`做个人`/`糟糕` 等在 5000 条里出现 0–1 次被 `min_df=2` 剔除，属 OOV。三套评测集无一条命中片段 < 3，故 75% 指标未暴露此缺陷。
- **方案 A+B**：A 低覆盖兜底——`LinearEmotionClassifier.classify` 命中片段 < 3 时回退词典规则（`predict_proba` 仍返回原始分布），挡住 `hi`/重复字串/单字母；B 定向补语料——`scripts/emotion/build_extra_v4.py` 生成 822 条（`train_extra_v4.json`：正常短评、网络吐槽「不当人/做个人/画饼/牛马」、中性英文/占位/测试串、带感叹号通知、中性流程描述），并与三套评测集做 8 字子串去重；`export_model.py` 合并两批语料、`C=20` 重训导出 `emotion_linear_v4.bin.gz`（255 KB）。
- **取舍**：网格 12 组（extra 权重 0.5–2.0 × C 5/10/20）线上 probe 27/27 全对，`test_v4` 最高仅 74.4%（v3 75.0%）——下降来自补语料本身、不可通过调参规避，接受 0.6pp 换线上短句正确。`blind_300` 99.0%、`holdout_180` 92.8%（v3 91.7%）。
- **测试与验证**：`test_emotion.py` 新增 3 项（线上四错例、常见短评、低覆盖回退），parity 夹具重生成 22 条；重建镜像后端 **72 passed**；端到端经 Nginx 创建 8 条错例/短评 → 8/8 正确（「公司不当人啊！」negative −0.948、「公司做个人吧」negative −0.971、hi neutral、重复字 neutral、太棒了 positive 0.798、真厉害 positive 0.896、太差了 negative −0.997、测试 neutral）；800 字重复串被 API「内容不能超过 500 字」拦截，故低覆盖兜底实际触发上限为 ≤500 字。`reset_demo.sh` 恢复 8/10/31。
- **文档**：README / SPEC（D9、§6.1、v4 修正记录）/ ARCHITECTURE / OPERATIONS 同步 v4、74.4%、低覆盖兜底。

### 交付后增量加固（七，2026-12-17）：v5「一半一半」混合训练

- **诉求与前置核查**：用户认为 5000 条职场语料太少、问网上有无现成语料；先只读核查公开语料质量（`.tmp_eval/datasets/quality_probe.py`，不训练、不改生产代码）：`SetFit/amazon_reviews_multi_zh` 中文 20 万条、五星各 4 万，汉字:拉丁约 91:1，中位 37 字、≤32 字占 40.9%，与评测集 8 字子串重合 44/200000（0.02%）；`lansinuote/ChnSentiCorp` 9600 条中位 76 字、≤32 字仅 5.9%。关键冲突：三星「中性」实为「物流快但封面褶皱 / 一般般」式褒贬抵消，与本项目「通知 / 流程 / 陈述」中性口径不一致 → 剔除三星，中性仍用职场语料。
- **隔离实验**（`.tmp_eval/mix_train_eval.py` / `MIX_TRAIN_REPORT.md`，不入库）：评测三件套全程不参与训练与调参；公开语料过滤 1–2 星→负、4–5 星→正、长度≤32 字、汉字≥2、与评测集 8 字子串重合与训练文本完全重复者剔除，得负 28,068 / 正 36,525 条候选池。M1（职场抽一半 2911 + Amazon 按其中正负补 1953，中性被稀释到 958）：`test_v4` 74.4%→**71.9%**、`holdout` 90.0%、`blind` 97.7%、线上 probe 26/28（「测试」→正、重复字→负）——证明中性不能稀释。M2（正负来源各半、中性全留：职场 5822 + Amazon 1945 正/1961 负 = 9728）：`test_v4` 74.4%→**75.0%**、`holdout` 92.8%→**93.9%**、`blind` 99.0%→**99.3%**、probe **28/28**，三套全面小幅提升且无线上回归 → 采用 M2。
- **落地**：新增 `scripts/emotion/build_amazon_mix_v5.py`（可复现切片，docstring 给出从 HF 重下语料的方法）与 `scripts/emotion/data/train_amazon_mix_v5.json`（3906 条）；`export_model.py` 纳入第三批语料、输出 `emotion_linear_v5.bin.gz`（596 KB，词表 47,929，C=20 不变）；`linear.py` 默认路径切到 v5，v4 权重保留回退；`gen_parity.py` / `emotion_model_parity.json` 重生成，运行时与 sklearn 概率最大差 5.8e-8、标签 0 分歧；`test_emotion.py` 注释同步。README / SPEC（D9、§6.1、AC-21、v5 记录）/ ARCHITECTURE / OPERATIONS 同步。
- **边界（如实记录）**：提升幅度很小（主测试集 +2 条），真实公开语料只贡献正负极性、不带入职场中性语义；职场/LLM 语料标签仍待人工复核；3 星「中性」与项目口径冲突未采用；v4 权重保留在仓库中，回退路径不变（`EMOTION_ENGINE=rule` 或换回 v4 文件）。
