# 实时评论墙（WishingWall）

多人实时协作的评论墙：Vue 3 + FastAPI + MySQL + Redis，支持 WebSocket 实时同步、多实例横向扩展与情绪着色。

> 当前进度：**M5 已完成（2026-12-16）**，M1~M5 全部交付：基础设施、静态墙与交互、实时同步与多实例、情绪引擎/着色/占比条/智能整理、视觉与错误/空态打磨、备份恢复脚本、压测实测与文档。
> 文档索引：[需求与验收 AC-01~32](docs/SPEC.md) · [执行计划与完成记录](docs/PLAN.md) · [架构说明](docs/ARCHITECTURE.md) · [实时协议](docs/PROTOCOL.md) · [运维与容量手册（含压测实测）](docs/OPERATIONS.md)。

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

广播扇出是单进程 CPU 密集操作，生产/压测可在每个 api 容器内起多个 worker（各自独立事件循环并经 Redis 同步广播，`DB_POOL_SIZE`/`DB_MAX_OVERFLOW` 与 MySQL `max_connections=500` 配套）：

```bash
API_WORKERS=4 docker compose up -d --scale api=2
```

压测实测结论是"1,000 连接可连、0 错误、0 丢帧，但扇出延迟未达 5.5 的服务端 P95<100ms / 端到端 P95<500ms 目标"，详见 [`docs/OPERATIONS.md`](docs/OPERATIONS.md) §5（含复现命令、瓶颈分析与优化路线）。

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

## 运维：备份、恢复与压测

```bash
# 逻辑备份（mysqldump --single-transaction + gzip + 上传头像归档 tar.gz，默认各保留 ./backups 最新 7 份）
sh scripts/backup.sh
# 从最新归档恢复（重建库 -> 导入 -> 恢复上传头像 -> 清 Redis 易失状态 -> 重启 api -> 等 /api/health 恢复）
sh scripts/restore.sh
# 压测（需系统 Python 3.11+ 与 websockets==13.1；1,000 连接 / 100 写/秒×5 分钟 / 300 写/秒×10 秒）
python -m pip install "websockets==13.1"
python scripts/loadtest.py --connections 1000 --writers 160 --observers 20 \
  --sustained-rate 100 --sustained-seconds 300 --burst-rate 300 --burst-seconds 10 \
  --shards 5 --json-out loadtest-result.json
# 5,000 卡快照基准（写入 5,000 条 bench-* 卡片 → 计时 GET /api/cards 20 次 → 清理）
python scripts/bench_snapshot.py --cards 5000 --rounds 20 --json-out snapshot-result.json
# 一键回归（后端 pytest + 前端 Vitest + 构建）
sh scripts/verify.sh
```

备份/恢复已实测「备份 → 清空 → 恢复」前后行数与内容校验一致（含上传头像归档配对恢复）；压测实跑数据、各容器 CPU/RSS、未达标项与瓶颈分析见 [`docs/OPERATIONS.md`](docs/OPERATIONS.md)；5,000 卡快照实测游客 P95 285ms / 登录 304ms（目标 <1s，见 OPERATIONS §5.9）。压测会写入大量临时账号与卡片，跑完请执行 `sh scripts/reset_demo.sh`。

## 服务与端口

| 服务 | 说明 | 宿主端口 |
|---|---|---|
| nginx | 前端静态资源 + `/api`、`/ws` 反向代理 | `${WEB_PORT:-8088}` |
| api | FastAPI（默认 1 个实例，可 `--scale api=2`），不直接暴露端口 | — |
| mysql | MySQL 8.0，数据卷 `mysql_data` | 仅内网 |
| redis | Redis 7，AOF 持久化，数据卷 `redis_data` | 仅内网 |

## 已实现接口（M1–M5 + 个人资料）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 检查 MySQL / Redis 连通性，返回实例主机名与延迟；异常返回 503 |
| POST | `/api/auth/register` | 注册（账号 3–20 位字母/数字/下划线/中文，密码 6–30 位，昵称 1–20 字选填、默认同账号），成功后自动登录 |
| POST | `/api/auth/login` | 登录（`remember: true` 时 Cookie 30 天有效，否则浏览器会话级）；错误统一提示「账号密码错误！」 |
| POST | `/api/auth/logout` | 登出，服务端会话立即失效 |
| GET | `/api/auth/me` | 当前登录用户；未登录返回 401 |
| PATCH | `/api/auth/profile` | 修改昵称（登录；1–20 字，首尾空白去除；返回 `{user}`；广播 `user.updated`） |
| POST | `/api/auth/avatar` | 上传头像（登录；multipart `file`；仅 PNG/JPEG/WebP、按魔数识别、默认上限 2MB，可用 `AVATAR_MAX_BYTES` 调整；413 `FILE_TOO_LARGE` / 400 `VALIDATION`；返回 `{user}`；广播 `user.updated`） |
| DELETE | `/api/auth/avatar` | 重置为默认字母头像（登录；删除旧上传文件；返回 `{user}`；广播 `user.updated`） |
| GET | `/api/cards` | 卡片快照 `{cards,total,updatedAt,likedCardIds}`（匿名可读） |
| GET | `/api/cards/{id}` | 单张卡片（匿名可读） |
| POST | `/api/cards` | 发表卡片（登录；内容白名单净化、1–500 字、坐标钳制、情绪引擎计算 label/score；201） |
| PATCH | `/api/cards/{id}` | 编辑自己的卡片（登录 + 作者校验；403；重新计算情绪） |
| POST | `/api/cards/{id}/move` | 移动自己的卡片（登录 + 作者校验；坐标钳制） |
| POST | `/api/cards/{id}/like` | 点赞/取消点赞（登录；不能赞自己的卡；切换返回 `{cardId,count,liked,meta}`） |

错误响应统一为 `{"code": "...", "message": "..."}`（如 `VALIDATION` / `UNAUTHENTICATED` / `FORBIDDEN` / `CONFLICT` / `RATE_LIMITED`）。

## 实时同步（M3）

- 前端通过同源 WebSocket `/ws` 连接（游客只读、登录后进入在线名单）；所有写操作（发表/编辑/拖动/点赞）都走 WS 的 `card.create/update/move/like`，带 `opId` 幂等键。
- 写路径：实例校验会话/权限/限流/opId → MySQL 事务提交 → `INCR wall:seq` → `PUBLISH wall:events`；**所有实例（含发起实例）** 的订阅端收到后扇出给各自本地连接，另向发起连接回 `op.ack` / `op.error`。
- 修改昵称/头像后广播 `user.updated`：各端把缓存卡片作者、在线名单与当前登录用户同步为新资料；同时该用户所有 `presence:conn:*` 与各实例 WS 连接缓存的用户信息一并刷新，后续写入回包不会带旧资料。
- 连接建立后首帧为 `sync.snapshot`（含 `epoch/seq/cards/likedCardIds/online/meta`）；客户端检测 seq 跳号或 epoch 变化会 `sync.request` 拉快照对齐；断线按 `0.5→1→2→4→5s` 指数退避重连并整表替换。
- 在线状态在 Redis `presence:conn:{connId}`（TTL 30s，10s 续期，断开即删，5s 兜底对账）；同一用户多标签按人去重；>8 人折叠 `+N`。
- 心跳：服务端 15s ping、60s 无 pong 断开；浏览器离线时右上角显示「连接已断开，正在重连…」，恢复后自动补齐离线期间的操作。
- 完整消息格式、字段与错误码见 [`docs/PROTOCOL.md`](docs/PROTOCOL.md)。REST 写接口保留为兼容/调试路径，仍共用同一业务逻辑并广播事件。

## 拓展功能（M4）

- **情绪规则引擎**（`backend/app/emotion/`）：服务端对卡片纯文本做三分类 `positive / neutral / negative`，输出 `{label, score}`：
  - 词典（`lexicon.py`，独立文件可直接维护，词语权重可调；当前正面 149、负面 185）最长匹配优先；含「负责人 / 说好的 / 好像 / 好多 / 只好 / 正好 / 刚好 / 好不容易 等」11 个无情感复合词屏蔽表，避免字面命中「负责 / 好」；
  - 否定词窗口（情感词前 3 字内的「不/没/没有/别/未…」奇数个 → 极性翻转并降权 0.7，偶数个抵消；「特别」中的「别」不会误判；窗口不跨越前一个已匹配情感词，避免「不难解决」双重计数）；
  - 程度副词（「很/非常/太/特别…」加权；「有点/有些/稍微」降权；取紧邻情感词的那个）；
  - 标点语气（感叹号 / 波浪号轻微放大得分的绝对值；不改变 0 分）；
  - 「但/不过/却/然而…」转折分句：转折前分句权重 0.8，最后一个分句 1.2（后句主导）；「不但」不算转折；
  - 汇总 `score` 与阈值比较（`> +阈值` 正面、`< -阈值` 负面，默认阈值 `0.5`，可用环境变量 `EMOTION_THRESHOLD` 覆盖）；无情感词、纯表情、纯符号均返回 `neutral`、`score = 0`。
  - `EmotionClassifier` 为 `Protocol`，`card_service` 只调用 `classify_text(text)`，未来可替换为模型/LLM 而不改调用方；单条耗时远小于 20ms，无网络依赖。
  - 创建 / 编辑卡片时实时计算并入库（`emotion` + `emotionScore`）；种子数据保留人工校对标签，启动时预计算分数，测试断言 10 条种子全部与规则一致。
  - 样例集：`backend/tests/data/emotion_samples.json`（91 条，覆盖正/负/中、否定、但/不过转折、无情感复合词、网络用语、感叹/波浪号、纯表情、纯符号），当前准确率 100%，测试要求 ≥ 90% 并固化；词典在 2026-12-17 对照 HowNet 与大连理工情感词表（经 cnsenti 仓库）筛选补齐，并在 109 条职场反馈 dev 集上验证（66.1% → 99.1%，剩余 1 条为长距离否定规则限制）。
- **情绪着色**：卡片底色 `#E1FCE4`（正面）/ `#F2F3F7`（中性）/ `#FFE9EE`（负面），正文保持深色；编辑导致情绪翻转时底色随广播以 240ms 过渡切换；选中卡片右上角显示「正面 / 中性 / 负面」小标签（作者选中时「编辑」按钮左移避让）。
- **情绪占比条**：顶部计数下方居中 440×24 全圆角胶囊堆叠条（`EmotionRatioBar.vue`），三段颜色 `#48D06A / #B7B9C1 / #FF5C7A`，宽度按占比、`宽度 ≥ 68px` 才显示段内白字「正面 46%」，否则仅保留颜色与 tooltip（含条数）；百分比用**最大余数法**取整、三段之和恒为 100（同余数按正面→中性→负面的固定顺序）；卡片为 0 时显示灰条 +「暂无反馈」；数据变化时宽度过渡动画。
- **智能整理**：工具栏右侧黑色胶囊按钮「智能整理」（星形图标），激活后变蓝并显示「恢复布局」：
  - 纯前端派生视图（`lib/emotion.ts` 的 `organizeLayout` 纯函数），不修改 `card.x/y/rotation`，不产生任何写库 / WS 写请求；
  - 卡片按情绪分三列：左列正面、中列中性、右列负面；列宽 300、列间距 32、整体在 1820 画布水平居中（列中心 x = 578 / 910 / 1242）；列内按原始 `y` 升序、间距 24px、旋转统一为 0°；
  - 整理态下禁用拖动（点小手或按 `H` 会 toast「智能整理视图下不能拖动卡片」）；新增、编辑、点赞、选中详情可用；新增卡片按情绪进入对应列并自动定位到可见区域，编辑翻转情绪时卡片带过渡滑到新列；
  - 某一列卡片总高超过画布时（如某列挤入第 5 张卡），在整理视图内用滚轮上下平移列，滚到底可看到被画布裁掉的卡片，切回原始布局时滚动归零；
  - 再次点击「恢复布局」：全部卡片回到各自真实坐标与旋转角度，与整理前完全一致；刷新后仍是原始布局（整理态不持久化）。

## 已实现页面与交互（M2–M4）

- 打开首页即是 1820×1010 逻辑画布（按窗口等比缩放），10 条示例卡片带三色情绪底、胶带、旋转、作者/时间/点赞；顶部计数下方是实时情绪占比条。
- 未登录为只读预览：点赞/新增/编辑/拖动会弹登录框；右上角为「注册 / 登录」。
- 注册或登录后：点工具栏 `+` 再点画布空白处弹出「发表新想法」（600 宽，6 种格式，`n/500` 计数，Esc/遮罩关闭）；
  作者可点「编辑」或双击改自己的卡片；工具栏「小手」下可拖动自己的卡片；心形点赞他人卡片，刷新后保持。
- 接近 500 字的长卡片在卡片内折叠为 10 行，可「展开 / 收起」。
- 卡片位置钳制在可见画布内：左侧避开 72px 在线成员栏并留 12px 余量（中心 x 最小 234），点击新建或拖到最左都不会被侧栏遮挡；服务端同样按此规则钳制，历史越界卡片由迁移 `0002_sidebar_clamp` 一次性归一。
- 选中任意卡片时该卡片临时置顶（浮在其他卡片之上，保证正文、情绪标签与操作按钮不被遮挡）；取消选中或改选其他卡片后恢复原始层叠顺序，不持久化、不影响坐标与数据。
- 键盘操作：`Tab` 依次聚焦卡片（读屏会朗读作者与内容摘要），`Enter` 选中、自己的卡片选中后再按 `Enter` 进入编辑，`Space` 选中，`Esc` 取消选中；卡片内的「展开/收起」「编辑」「点赞」按钮均可键盘到达并操作。
- 多人在线：左侧在线栏实时显示当前在线成员（同一账号多标签只算一人）；任一端发表、编辑、拖动、点赞，其他浏览器无需刷新即时同步；右上角时间随每次成功写入更新（本端保存显示「已保存」，远端写入显示「已更新」）。
- 会话过期处理：写操作（发表/编辑/拖动/点赞）若遇到会话已失效（他处登出、会话被清理等），乐观更新自动回滚，toast 提示「登录已失效，请重新登录」并弹出登录框；若此时正在发表弹窗中，登录层盖在弹窗之上、草稿内容保留，重新登录后可直接再次提交。
- 智能整理：点工具栏右侧「智能整理」进入三列情绪视图，再点「恢复布局」还原原始坐标与旋转；选中任意卡片可看到右上角情绪小标签。
- 个人资料：注册时可填昵称（选填，默认同账号）；登录后点左下角头像打开账户菜单 →「编辑资料」，可改昵称（1–20 字）、上传头像（PNG/JPG/WebP，≤2MB，本地即时预览）或恢复默认字母头像。保存后自己的卡片、在线栏与其他在线浏览器中的显示实时更新，刷新后保持；头像文件持久化在 `avatar_uploads` 卷并随备份/恢复一并处理。

## 开发与测试

后端（在容器内跑测试，自带 MySQL/Redis 网络）：

```bash
# 单元测试
docker compose exec api pytest -q
# 集成测试（MySQL + Redis：认证、卡片 REST、WS 协议/广播/幂等/限流/presence/心跳、创建/编辑情绪计算）
docker compose exec -e RUN_INTEGRATION=1 api pytest -q
```

多实例验收（AC-30）：`docker compose up -d --scale api=2` 后开两个浏览器分别登录不同账号，任一端操作另一端应实时可见；停止其中一个 `wishingwall-api-*` 容器，其上的客户端会自动重连到存活实例。

前端：

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173，/api 与 /ws 代理到 localhost:8000
npm test           # Vitest（jsdom）63 passed：坐标换算、配色、净化、实时退避/seq 判定/会话过期判定、情绪占比/智能整理算法、占比条/卡片/工具栏/侧栏/资料弹窗/toast 组件与 wall store 资料同步
npm run build      # vue-tsc 类型检查 + 生产构建
```

当前测试基线（2026-12-17）：后端 `RUN_INTEGRATION=1 pytest -q` → **58 passed**；前端 `npm test` → **63 passed**，`npm run build` 通过。一键回归：`sh scripts/verify.sh`（栈需已启动、前端已安装依赖）。CI（`.github/workflows/ci.yml`）在 push/PR 时执行等价检查：后端在容器内跑 pytest（MySQL/Redis 由 compose 提供），前端跑 Vitest 与类型检查/构建。

## 目录结构

```
backend/            FastAPI 应用、Alembic 迁移、测试
frontend/           Vue 3 + TypeScript + Vite
deploy/             nginx 配置、api 容器入口脚本
scripts/            reset_demo.sh（重置演示数据）、backup.sh / restore.sh（备份恢复）、loadtest.py（压测）、bench_snapshot.py（快照基准）、verify.sh（一键回归）
docs/               SPEC.md（需求与验收）、PLAN.md（执行计划）、ARCHITECTURE.md（架构）、PROTOCOL.md（实时协议）、OPERATIONS.md（运维与容量）
backend/app/emotion/    情绪词典（lexicon.py）与规则分类器（classifier.py，EmotionClassifier 协议）
```
