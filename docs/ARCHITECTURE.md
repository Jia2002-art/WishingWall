# 架构说明（ARCHITECTURE）

> 适用版本：M5（2026-12-16）。需求与验收见 [`SPEC.md`](SPEC.md)，实时协议见 [`PROTOCOL.md`](PROTOCOL.md)，容量与压测结果见 [`OPERATIONS.md`](OPERATIONS.md)。

## 1. 总览

WishingWall 是一面多人实时评论墙：浏览器在 1820×1010 的逻辑画布上看到所有人发表的贴纸卡片，可注册登录、发表富文本想法、编辑/拖动自己的卡片、给他人点赞；任意一端的写操作都会经服务端提交并实时广播给所有在线浏览器。在此基础上提供情绪三分类着色、顶部情绪占比条与三列「智能整理」视图。

设计目标是把「多实例实时协作」做成**可解释、可运维、可复现**的真实项目形态，而不是单进程演示：

- **服务端权威状态**：MySQL 是唯一业务数据源；所有写入先落库再广播。
- **无状态 API 实例**：会话、在线状态、全局序号、幂等键、限流计数全部放 Redis；进程内只保留本实例的 WebSocket 连接表。因此可随时 `--scale api=2` 或重启任一副本。
- **单写路径**：WebSocket 写操作与保留的 REST 写接口共用 `card_service` 事务逻辑与广播事件；前端正常操作只走 WS。
- **可降级与自愈**：客户端断线指数退避重连、快照整表对齐、`opId` 幂等、`seq/epoch` 连续性检测。

```
                    ┌──────────────────────────── 浏览器（Vue 3 + TS）────────────────────────────┐
                    │ WallView / StickerCard / EmotionRatioBar / 弹窗 / Pinia stores / WallSocket │
                    └───────────────┬──────────────────────────────────┬──────────────────────────┘
                       HTTP /api/*  │                                  │ WS /ws（Cookie 会话）
                                    ▼                                  ▼
                    ┌───────────────────────────── Nginx ────────────────────────────────────────┐
                    │ 静态资源（Vue 构建物）+ gzip + 安全响应头                                  │
                    │ /api → api:8000（Docker DNS resolver 127.0.0.11，动态解析多副本）          │
                    │ /ws  → api:8000（Upgrade，长超时）                                         │
                    └───────────────┬──────────────────────────────────┬──────────────────────────┘
                                    │ 轮询/多副本                        │ 轮询/多副本
                         ┌──────────▼──────────┐            ┌──────────▼──────────┐
                         │  FastAPI 实例 api-1  │            │  FastAPI 实例 api-2  │  （--scale api=2）
                         │  REST + WS Hub       │            │  REST + WS Hub       │
                         └──────┬────────┬──────┘            └──────┬────────┬──────┘
                                │        │                          │        │
              ┌─────────────────┘        └─────────────┬────────────┘        └───────────────┐
              ▼                                          ▼                                   ▼
   ┌──────────────────────┐                ┌──────────────────────────┐          ┌──────────────────┐
   │ MySQL 8（InnoDB）     │                │ Redis 7                  │          │ 同一实例本地连接  │
   │ users/cards/likes    │                │ Pub/Sub wall:events      │          │ 表（进程内）      │
   │ Alembic 迁移          │                │ wall:presence            │          └──────────────────┘
   └──────────────────────┘                │ presence:conn:* (TTL)    │
                                           │ sess:* / wall:seq/epoch  │
                                           │ op:* / rl:*              │
                                           └──────────────────────────┘
```

部署形态：`docker compose` 四服务 `nginx` / `api` / `mysql` / `redis`；`api` 默认 1 副本，`docker compose up -d --scale api=2` 扩到 2 个（验收 AC-30 与压测使用，见 OPERATIONS）。

## 2. 目录与分层

```
backend/app/
  main.py                FastAPI 应用装配：中间件、路由（/api、/ws）、启动/关闭 hub
  config.py              pydantic-settings 环境配置（DB/Redis/Cookie/限流/情绪引擎与阈值/WS）
  db.py                  SQLAlchemy 2 async engine/session（aiomysql）
  redis_client.py        redis.asyncio 客户端
  errors.py              AppError + 统一错误响应 {code,message}
  security.py            scrypt 密码哈希、会话 token、Redis 会话键（只存 token 哈希）
  bootstrap.py           MySQL GET_LOCK 串行化的迁移/seed 引导（多实例并发启动安全）
  api/                   HTTP 路由：auth.py / cards.py / health.py / deps.py
  ws/                    router.py（握手/Origin/快照/心跳/帧分发）
                         hub.py（本实例连接表、有序发送队列、Redis 订阅扇出、presence 对账）
                         ops.py（WS 写路径：会话复核/幂等/事务/广播/ack）
  services/              auth_service.py / avatar_service.py / card_service.py / card_rules.py / richtext.py / realtime.py
  emotion/               linear.py（随包线性模型推理，纯标准库，默认）+ data/emotion_linear_v5.bin.gz（v4 保留回退）/
                         classifier.py（规则回退引擎 + Protocol / EmotionResult）/ lexicon.py（规则词典）
  models/                user.py / card.py / like.py
  seed.py                幂等种子（8 演示账号 + 10 卡片）；--reset 清数据、清理上传头像并轮换 epoch
  static/avatars/        种子头像（来自原型导出）
  static/uploads/        用户上传头像（运行期写入，命名卷 avatar_uploads，已 gitignore）
backend/alembic/         Alembic 迁移
backend/tests/           pytest 单测 + 集成（MySQL/Redis/双 Hub/双实例模拟）
frontend/src/
  views/WallView.vue     画布舞台、工具、选中/拖拽、整理态、弹窗编排、写错误处理
  components/            StickerCard / EmotionRatioBar / WallToolbar / SidebarNav / TopInfo / AuthModal / ComposeModal / ProfileModal / Toast / 图标
  stores/                wall.ts（WS 快照/广播/乐观点赞/重连状态）、auth.ts、toast.ts
  lib/                   canvas.ts（坐标/钳制）、realtime.ts（WallSocket/退避/seq 判定）、
                         emotion.ts（占比最大余数法/三列整理布局）、richtext/sanitize/format/content
  styles/                tokens.css（设计 token）、base.css
  api/                   http.ts / auth.ts / cards.ts（REST）
deploy/                  nginx.conf、docker-entrypoint-api.sh
scripts/                 reset_demo.sh / backup.sh / restore.sh / loadtest.py
```

后端分层约定：**api/ws 路由层只做协议与入参** → **service 层做权限、校验、事务与规则**（`card_service` 是卡片写入唯一入口）→ **model 层持久化**。情绪引擎、几何规则、富文本净化都是纯函数服务，可独立单测。

## 3. 数据模型

| 表 | 关键字段 | 说明 |
|---|---|---|
| `users` | `id, username(unique), nickname, password_hash, avatar_type, avatar_value, is_demo, created_at` | 密码仅存 `scrypt` 加盐哈希；头像为种子图片（`image` 且 value 为无扩展名 hash）、用户上传图片（`image` 且 value 含 `.`，指向 `static/uploads/avatars/`）或字母头像（`letter` + 颜色序号）；昵称可改（1–20 字） |
| `cards` | `id(char36), author_id(FK), content_html, content_text, x, y, rotation, emotion, emotion_score, created_at, updated_at` | `emotion ∈ positive/neutral/negative`；`rotation` 由 `sha256(id)` 决定 ±4°；坐标为中心锚点逻辑坐标 |
| `likes` | `id, card_id, user_id, created_at`，唯一约束 `(card_id, user_id)` | 点赞去重与取消的数据库保证 |
| `alembic_version` | 版本号 | 表结构迁移由容器入口自动执行 |

Redis 键空间（全部可重建，不存业务真相）：

| 键 | 类型/TTL | 用途 |
|---|---|---|
| `sess:{sha256(token)}` | string / 30 天或浏览器会话 | 登录会话（`remember`） |
| `wall:seq` / `wall:epoch` | string | 全局事件序号 / 数据集纪元（`seed --reset` 轮换） |
| `wall:events` / `wall:presence` | Pub/Sub 通道 | 卡片事件 / 在线名单变化广播背板 |
| `wall:updated_at` | string | 顶部「已更新」时间；缺失时回退 `MAX(cards.updated_at)` |
| `presence:conn:{connId}` | hash / TTL 30s | 连接级在线信息（10s 续期，断开立即删，5s 兜底对账） |
| `op:{userId}:{opId}` | string / TTL 600s | 写操作幂等记录（pending / ack 结果 / error） |
| `rl:write:{userId}` | counter / 10s | 每用户写限流 30 次/10 秒 |
| `rl:login:{ip}:{username}` | counter / 60s | 登录失败限流 5 次/分钟 |

## 4. 关键流程

### 4.1 读取与实时同步

1. 浏览器加载 SPA，`auth.restore()` 调 `GET /api/auth/me` 确认身份。
2. `WallSocket` 连接同源 `/ws`（携带会话 Cookie；游客也可连，只读）。服务端校验 Origin 白名单，注册连接，先发 `sync.snapshot`（`epoch/seq/cards/likedCardIds/online/meta`），再开始发送增量。
3. 客户端 `checkSeq` 检查事件 `seq/epoch`：跳号或 epoch 变化时暂停应用事件、发送 `sync.request` 拉新快照并重放缓冲队列；`seq <= snapshot.seq` 的旧事件忽略。
4. 服务端每条连接有独立有序发送队列；事件在实例内只序列化一次（紧凑 JSON，UTF-8 bytes），随后原样进入各连接队列由每条连接的 writer 以二进制帧 `send_bytes` 发送（免去逐连接 `str.encode`）。writer 不设等待窗口，只在队列已有积压时把至多 `WS_BATCH_MAX` 条 / `WS_BATCH_MAX_BYTES` 字节的已排队消息合并为一个 JSON 数组帧发送（低负载仍是单对象帧）。`sync.snapshot` 之前到达的广播进入该连接的 buffer，flush 后按序发送，保证快照与增量不交错。队列与 buffer 都有上限（`WS_OUTBOX_MAX`，默认 4096 帧）；超限的慢消费者会被 writer 以 `1013` 关闭并清理，客户端退避重连后用新快照追平，避免延迟与内存无界增长。入站单帧上限 64KB（uvicorn `--ws-max-size`，`WS_MAX_SIZE`），超限由协议层以 `1009` 关闭。协议细节见 `PROTOCOL.md` §3「帧格式与批量发送」。
5. 在线状态：已登录连接写 `presence:conn:{connId}`，断开/登出即删；`PUBLISH wall:presence` 通知所有实例重算在线名单并广播 `presence.updated`；每个实例对短时间内的连接/断开风暴做 0.2s 合并（`ws_presence_debounce`），避免成批登录时把全量在线名单反复广播给所有连接；同一用户多标签按 `userId` 去重。
6. 心跳：服务端 15s 发应用层 `ping`，60s 未收到 `pong` 以 4001 关闭；客户端 45s 静默看门狗主动重连。

### 4.2 写入路径（唯一业务路径）

```
WS frame card.create/update/move/like(opId, payload)
  → ops.process_op:
      会话复核（Redis 查 sess:*，他处登出立即失效）→ UNAUTHENTICATED
      opId 幂等 SET NX EX 600（重复请求重放 ack/error）
      → card_service 事务：
          作者/自赞/入参/坐标/字数/富文本白名单校验（失败 AppError 并缓存 error）
          写 MySQL（行锁 / 外键 / 唯一约束）→ 新卡片重算情绪
          wall:updated_at = now
      → Redis INCR wall:seq → PUBLISH wall:events（事件带 seq/epoch/opId/actorId/meta）
      → 向发起连接回 op.ack / op.error
  → 所有实例 hub._subscribe_loop 消费 wall:events → 扇出本地连接
```

- 限流：每用户 `rl:write:{userId}` 30 次/10 秒，超出 `RATE_LIMITED`；登录失败 5 次/分钟。
- REST 写接口（`POST/PATCH /api/cards` 等）保留为兼容与调试路径，复用同一 `card_service` 与广播，事件 `opId=null`（不参与幂等与本地来源判断）。
- 前端乐观更新：仅点赞做乐观计数/状态，失败回滚；其余操作等 `op.ack`/广播合并。本端写入显示「已保存」，远端/快照显示「已更新」。
- 会话过期：WS 写返回 `UNAUTHENTICATED` 时，前端清空本地身份（触发以游客重连）、提示「登录已失效，请重新登录」并弹出登录框；若当时正打开「发表新想法」弹窗，草稿保留在登录框下方，重新登录后可直接再次提交。

### 4.3 断线与多实例切换

- 客户端重连退避 `0.5→1→2→4→5s`（含 ≤20% 抖动），重连成功以 `sync.snapshot` **整表替换**。
- Nginx 使用 `resolver 127.0.0.11 valid=10s` + 变量式 `proxy_pass $api_upstream`，不缓存单个 API IP；停掉一个实例后新连接自动落到存活实例。
- 实例崩溃时其 `presence:conn:*` 依赖 30s TTL 自然过期，并有 5s 兜底对账清理；不会留下永久幽灵在线。
- 容量扩展：`--scale api=N` 增加实例（每个实例自带 Redis 订阅与本地连接表）；每个容器内可用 `API_WORKERS=2..4` 起多个 uvicorn worker（各自独立事件循环、连接表与数据库连接池，经 Redis 收发同一份事件流），适合广播扇出这种 CPU 密集场景。

### 4.4 富文本安全与几何规则

- 服务端 `services/richtext.py` 用 `HTMLParser` 白名单净化（仅 `b/i/u/s/ul/ol/li/br`，别名归并、危险标签连内容丢弃、属性全丢、文本转义、错配平衡、`li` 隐式闭合），纯文本 1–500 字（去空白计数）；前端 `lib/sanitize.ts` 用 DOMParser 兜底，粘贴/拖入内容降级为纯文本。
- 几何规则前后端同算法（`backend/app/services/card_rules.py` 与 `frontend/src/lib/canvas.ts`）：卡片宽 300、高 `94 + 行数×22`（按 CJK=1/其他=0.5 每行 18 单位估算，最多 10 行）、中心锚点钳制 `x∈[234,1670]`（左侧 72px 固定在线栏 + 12px 余量，含旋转不遮挡）、`y∈[h/2, 1010-h/2]`、旋转 `sha256(id)` 定 ±4°。保存前服务端重新按同一规则钳制，防止伪造越界坐标。迁移 `0002_sidebar_clamp` 将历史落在侧栏下的卡片 `x` 一次性归一到 `234`。
- 选择层级：卡片层整体位于顶部信息条/工具栏下方（z-index 10 < 30）；选中卡片在卡片层内临时 `z-index:15` 置顶，保证内容、情绪标签与按钮不被其他卡片遮挡；取消选中/改选他人即恢复 DOM 原层叠顺序（纯本地状态，不影响数据）。

### 4.5 情绪引擎与拓展视图

- `emotion/linear.py`（默认引擎，2026-12-17 起）：`LinearEmotionClassifier` 读取随包 `data/emotion_linear_v5.bin.gz`（596 KiB：magic + JSON header + 47,929 项词表 + float32 idf + 3×词表 coef；v4 权重保留可回退），用纯标准库复刻 sklearn `TfidfVectorizer(analyzer="char", ngram_range=(1,4), min_df=2, sublinear_tf=True, norm="l2")` 的 transform（小写、`\s\s+` 空白压缩、n-gram 计数、`1+ln(tf)`×idf、L2）与 LogisticRegression（C=20）决策/softmax；`score = P(positive) − P(negative)`，空/纯空白 → `neutral, 0`。命中词表片段 < 3 个时 `classify` 回退词典规则（低覆盖兜底，`predict_proba` 仍返回原始分布）。模型由 `scripts/emotion/export_model.py` 在 5000 条合成短句 + 822 条定向补充 + 3906 条 Amazon zh 公开短评（正负各半、中性全留职场语料）上重训导出，逐条校验运行时与 sklearn 输出一致（概率误差 < 1e-7）；容器实测加载 ~0.5 s/worker、短句 0.04 ms、500 字 ~0.6 ms。评测：独立手写 360 条 75.0%（v3 75.0%、v4 74.4%，规则 48.9%）；同分布 blind_300 99.3% / holdout_180 93.9% 仅回归参考；长文本/多主题为已知盲区（10 条人工策展种子长文案仅 4 条一致，故种子卡片不依赖引擎）。线上截图错例（「公司不当人」/「做个人吧」→ 负面、`hi`/重复字串 → 中性）已修复。
- `emotion/classifier.py`（回退引擎，`EMOTION_ENGINE=rule`）：`RuleBasedEmotionClassifier` 实现 `EmotionClassifier` Protocol；词典独立在 `lexicon.py`（当前正面 149、负面 185，2026-12-17 对照 HowNet / 大连理工情感词表筛选补齐）。先屏蔽无情感复合词（`NEUTRAL_COMPOUNDS`：负责人 / 说好的 / 好像 / 好多 / 只好 / 正好 / 刚好 / 好不容易 等 11 项）→ 按转折词分句 → 最长匹配词典 → 否定窗口（前 3 字，奇数翻转并 ×0.7、偶数抵消；屏蔽「特别/不错/不但」等复合词；窗口不跨越前一个已匹配情感词，避免「不难解决」双重计数）→ 紧邻程度副词（「有点/稍微」降权）→ 感叹号/波浪号放大绝对值 → 转折分句权重（前 0.8/末 1.2，「不但」不切分）→ 阈值（默认 0.5，可 `EMOTION_THRESHOLD` 覆盖）；无情感词/纯表情/纯符号 → `neutral, 0`。创建/编辑时入库 `emotion` 与 `emotion_score`；`app.emotion.__init__` 按 `settings.emotion_engine`（默认 `model`）缓存引擎单例并暴露 `get_classifier / classify_text`，`card_service` 调用方无感；种子卡片保留人工策展标签 + 固定占位分（±1 / 0）。
- 卡片底色三色 token：正面 `#E1FCE4` / 中性 `#F2F3F7` / 负面 `#FFE9EE`，编辑翻转时 240ms 过渡。
- 占比条：前端由当前卡片集合计算，`computeEmotionShares` 用最大余数法保证三段之和恒为 100；段宽 <68px 省略段内文字保留 tooltip；空数据灰条「暂无反馈」。
- 智能整理：`organizeLayout` 纯函数把卡片按情绪排三列（列中心 578/910/1242、列宽 300、间距 32、列内按原始 y 升序、间距 24、旋转 0）；只是派生视图，不写库、不产生 WS 写帧；列超画布高度时滚轮平移并自动定位新增/编辑卡。

### 4.6 个人资料与头像

- **资料接口**：`PATCH /api/auth/profile {nickname}`（trim 后 1–20 字）、`POST /api/auth/avatar`（multipart `file`）、`DELETE /api/auth/avatar`（重置为 `letter` 头像 `str(user.id % 6)`），均需登录并返回 `{user}`；仅在值真正变化时广播。
- **头像存储**（`services/avatar_service.py`）：`avatar_value` 无 `.` 为种子图 `/api/static/avatars/<hash>.png`，含 `.` 为用户上传 `/api/static/uploads/avatars/<uuid>.<ext>`（落盘到 `static/uploads/avatars/`，由命名卷 `avatar_uploads` 在多副本/重建间共享；`seed --reset` 会清空上传目录）。上传读取 `avatar_max_bytes+1` 字节（`AVATAR_MAX_BYTES`，默认 2MB），按魔数嗅探 PNG/JPEG/WebP（不接受 SVG），超限 413 `FILE_TOO_LARGE`、非法 400 `VALIDATION`；原子写入，替换/重置时删除旧上传文件（种子文件不删）。
- **实时传播**：广播事件 `user.updated {userId, nickname, avatar, seq, epoch, actorId}`。`realtime.refresh_user_presence(user)` 扫描并重写该用户所有 `presence:conn:*` 的昵称/头像（保留 TTL）后触发 `wall:presence`；`Hub.apply_user_update(event)` 在订阅循环收到事件时刷新本实例各连接缓存的用户信息，避免该连接后续 WS 写回包（如 `card.create` 的 author）带旧资料。前端 `wall.applyUserProfile`/`applyCardEvent('user.updated')` 同步缓存卡片作者、在线名单与 `auth.user`。
- **前端交互**：注册可填昵称（选填，默认同账号）；`SidebarNav` 账户菜单「编辑资料」打开 `ProfileModal`，支持改昵称、选择图片（本地 `URL.createObjectURL` 预览、类型与大小前置校验）、恢复默认头像，保存后 toast「资料已更新」；401 时回落到登录流程。CSP `img-src` 允许 `blob:` 以支持本地预览。

## 5. 前端结构

- **状态**：`stores/wall.ts` 持有卡片、meta、在线列表、连接状态与 WS 客户端；`stores/auth.ts` 持有当前用户；`stores/toast.ts` 提示队列。
- **渲染**：`WallView.vue` 负责等比缩放舞台（`fitViewport`）、工具状态（选择/新增/手型）、选中与拖拽（3px 阈值，松手提交一次 `card.move`，失败回滚）、整理态派生布局与滚动、写错误统一处理（含会话失效重登）、弹窗编排与快捷键（`N` 新增、`V` 选择、`H` 拖动、`Esc` 取消/关闭）。
- **组件**：`StickerCard`（三色底、胶带、旋转、10 行折叠/展开、情绪标签、编辑、点赞、选中置顶）；`EmotionRatioBar`；`WallToolbar`（+ / 选择 / 小手 / 智能整理）；`SidebarNav`（在线名单、>8 折叠 +N、账户菜单含「编辑资料」）；`TopInfo`（计数、写入时间、连接/离线文案）；`AuthModal`（注册可选昵称）/ `ComposeModal` / `ProfileModal`（资料编辑）/ `ToastHost`。
- **样式**：设计 token 集中在 `styles/tokens.css`（主色 `#1677ff`、文字层级、线色、赞红 `#ff266f`、错误 `#ff264a`、成功 `#32c95a`、卡片圆角 24/阴影、弹窗/工具栏尺寸等），不含 UI 组件库；图标全部内联 SVG（`AppIcon.vue`）；`base.css` 含 `prefers-reduced-motion` 降级（关闭过渡/动画）。
- **可访问性**：弹窗 `role=dialog + aria-modal`，打开自动聚焦（登录框聚焦账号输入框、发表框聚焦编辑器），关闭后归还焦点给触发元素；toast 容器 `aria-live=polite`，错误类提示单独 `role=alert`；卡片为可聚焦的 `role=article`（`tabindex=0` + `aria-label` 作者/内容摘要/选中态），`Enter` 选中、自己的已选卡片再按 `Enter` 编辑、`Space` 选中、`Esc` 取消选中，键盘焦点使用 `:focus-visible` 高亮。
- **类型**：`types.ts` 定义 `Card/User/WallMeta/SyncSnapshot/WallEvent/ToolName` 等，严格 TS（`vue-tsc` 通过）。

## 6. 安全设计

- 密码 `scrypt(n=16384,r=8,p=1)` 加盐哈希；会话 token 32 字节随机，Redis 键只存 token 的 SHA-256，Cookie `HttpOnly + SameSite=Lax`（HTTPS 时 `Secure` 可配）。
- 所有写操作服务端鉴权与归属校验（不只靠前端隐藏按钮）；WS 握手强制 Origin 白名单；写接口二次校验会话，他处登出即时失效。
- 富文本白名单净化 + 长度/坐标范围校验；参数化 SQL（SQLAlchemy）；统一错误体不暴露堆栈；写限流 30 次/10s、登录失败限流 5 次/分钟。
- 头像上传：仅接受 PNG/JPEG/WebP（按魔数判定，不接受 SVG/HTML 等可执行内容），读取 `AVATAR_MAX_BYTES+1` 字节即判超限（默认 2MB，Nginx `client_max_body_size 3m`），文件名由服务端生成 UUID + 嗅探扩展名，不信任客户端文件名/类型；种子头像与上传文件分目录，删除旧文件时只允许操作上传目录内已知格式文件。
- API 所有 `/api/` 响应带 `Cache-Control: no-store`（避免浏览器/代理缓存含 `likedByMe` 与个人会话信息的响应）与 `X-Request-Id`（请求追踪）。
- Nginx 设置 `X-Content-Type-Options`、`X-Frame-Options`、`Referrer-Policy`、`Content-Security-Policy`（`default-src 'self'`，仅允许同源脚本/图片/接口与 `ws:` 连接，样式因卡片定位与 CSS 变量需 `'unsafe-inline'`）、`Permissions-Policy`（关闭摄像头/麦克风/定位/支付）；API/WS 不直接暴露宿主端口；MySQL/Redis 仅在 compose 内网。
- WebSocket 入站帧上限 64KB（防超大 JSON 解析 DoS），超限 `1009`；出站单连接积压上限 `WS_OUTBOX_MAX` 帧，超限以 `1013` 断开慢消费者，靠重连快照恢复（日志事件 `ws_outbox_overflow`）。
- 不硬编码密钥：默认值仅用于本地 compose 演示，`.env.example` 列出全部可覆盖项（`MYSQL_*`、`WEB_ORIGIN`、`COOKIE_SECURE` 等）。

## 7. 测试与可观测性

- 后端测试（`backend/tests/`，容器内 `RUN_INTEGRATION=1 pytest`，当前 69 项）：富文本净化/几何规则、卡片接口与权限、WS 单元（退避/协议工具/紧凑编码/presence 合并/慢消费者背压/Hub 用户缓存刷新）、真实协议集成（双 Hub 模拟跨实例广播、幂等、越权、限流、presence、心跳、断线补快照）、资料接口集成（昵称/头像生命周期、presence 刷新、类型与体积校验）、情绪引擎（默认随包线性模型：91 条样例与训练内回归、18 条 sklearn 参考输出 parity、空/符号边界、score 符号与确定性、延迟 <20ms；`EMOTION_ENGINE=rule` 回退：词典样例 100%、无情感复合词屏蔽、最长匹配与否定边界、阈值、种子一致；种子固定占位分）。
- 前端测试（Vitest + jsdom，当前 63 项）：坐标换算与钳制、净化、情绪占比/整理布局、实时退避与 seq 判定、主要组件交互与 props、toast 语义角色、卡片键盘操作与无障碍标签、资料弹窗与 store 资料同步。
- 一键回归：`sh scripts/verify.sh`（容器内后端 pytest + 前端 Vitest + 类型检查/构建）；CI `.github/workflows/ci.yml` 在 push/PR 时执行等价检查；快照基准 `python scripts/bench_snapshot.py`（见 `OPERATIONS.md` §5.9）。
- 浏览器走查：用本机 Chrome headless + CDP 驱动完整用户路径（临时脚本不入库），覆盖 AC-06~24 与真实双实例/断网场景。
- 日志：JSON 结构化日志（`requestId/connId/userId/event/耗时`），慢请求 >200ms 记 warning；关键事件（登录、越权拒绝、限流、ws_connect/ws_disconnect、情绪翻转、seed）都有独立 event 字段；`/api/health` 输出 MySQL/Redis 延迟与实例主机名。

## 8. 取舍与边界

| 决策 | 原因 | 本期边界 / 演进 |
|---|---|---|
| FastAPI + asyncio | I/O 密集（长连接 + 小事务），开发效率高；规格与协议不绑定语言 | 换 Java/Go 同样可行；瓶颈在 MySQL 单机提交，靠加无状态实例与 DB 升配扩展 |
| WS 广播 + Redis Pub/Sub | 标准的服务端权威广播模式；消息不持久化，状态在 MySQL 可重放快照 | 需要事件回放/消费组时再引入消息队列 |
| 不做 OT/CRDT | 仅作者可改自己卡片，冲突面小；服务端 LWW + 广播足够 | 若开放多人协同编辑需引入版本向量/CRDT |
| MySQL 8 单机 | 真实项目的迁移、备份恢复、多实例共享与运维生态 | 主从/PITR/读写分离为演进项 |
| Redis 7 单机 | 同时承担广播/会话/幂等/限流/presence，简单且低延迟 | Sentinel/Cluster 为演进项；挥发性键可重建，不影响业务正确性 |
| 智能整理纯前端派生 | 不污染真实坐标、无写库流量、退出即恢复 | 整理态不跨端同步（不同浏览器可各自整理） |
| 角色权限仅作者本人 | 需求未要求管理员删改/审核 | 演进：审核后台、举报、匿名发言、内容审核 |
| 卡片全量快照 | 5,000 卡片内简单可靠；gzip 后 1–2MB 量级 | 超过约 8,000 张演进为归档 / 视口范围加载 |
