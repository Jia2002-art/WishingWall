# 实时协议（WebSocket）

实现对应 `docs/SPEC.md` §5；M3 起**写操作唯一主路径是 WebSocket**，REST 写接口仅作兼容/调试并同步发事件。

## 1. 连接

- 地址：`/ws`（生产经 Nginx 反代，`Upgrade/Connection` 已配置；开发环境 Vite 代理 `/ws`）。
- 鉴权：读握手时的 `ww_session` Cookie（Redis 会话）。**游客也可连接**，只接收事件、不进入在线名单、写操作返回 `UNAUTHENTICATED`。
- `Origin` 白名单：`WEB_ORIGIN`（默认 `http://localhost:8088`）加 `WS_EXTRA_ORIGINS`（默认 `http://localhost:5173,http://127.0.0.1:5173,http://127.0.0.1:8088`）。不合法/缺失 Origin 在握手阶段直接 403（`close code 4403`）。
- 写操作时服务端会再次校验会话仍然有效（另一标签页登出后，旧连接的写操作立即返回 `UNAUTHENTICATED`）。
- 所有跨连接状态都在 Redis（`wall:seq` / `wall:epoch` / `wall:events` / `wall:presence` / `presence:conn:*` / `op:*`），实例进程内只保留本地连接表。

### 心跳

- 服务端每 `WS_PING_INTERVAL`（15s）发送 `{"type":"ping","ts":...}`；客户端回 `{"type":"pong"}`（任意收到消息都会刷新 `last_seen`）。
- 超过 `WS_PONG_TIMEOUT`（60s）无任何消息，服务端以 `4001` 关闭连接并清理 presence。
- 客户端额外有 45s 静默看门狗：服务端 ping 间隔为 15s，长时间无消息即主动断开重连。

## 2. 客户端 → 服务端

| `type` | 载荷 | 说明 |
|---|---|---|
| `card.create` | `{opId, x, y, contentHtml}` | 需登录；返回新卡 |
| `card.update` | `{opId, cardId, contentHtml}` | 仅作者 |
| `card.move` | `{opId, cardId, x, y}` | 仅作者；拖动过程不发送，松手后一次 |
| `card.like` | `{opId, cardId}` | 需登录；对己卡拒绝；切换语义（再次点赞=取消） |
| `sync.request` | `{}` | 请求重发 `sync.snapshot`（检测到 seq 跳号 / epoch 变化时使用） |
| `pong` | `{}` | 心跳应答（也接受 `ping`，会回 `pong`） |

- `opId`：客户端生成的唯一字符串（1–64 字符，前端用 `crypto.randomUUID()`）。服务端在 Redis `op:{userId}:{opId}` 执行 `SET NX EX 600`：
  - 首次：写入 `PENDING` 后执行；成功后把 `{ok:true, result}` 存入（TTL 600s），失败存 `{ok:false, error}`。
  - 重复提交同一 `opId`：直接重放已存的 ack 或 error，**不会重复落库/重复广播**；仍在处理中返回 `CONFLICT`。
- 限流：每用户写操作 `30 次 / 10 秒`（Redis `rl:write:{userId}`），超限返回 `RATE_LIMITED`。REST 写接口共用同一限流计数。

## 3. 服务端 → 客户端

### 帧格式与批量发送

- 服务端下行帧是 **UTF-8 JSON 的二进制帧（binary）**：服务端把事件在实例内序列化成 bytes 后直接 `send_bytes`，避免每条连接重复编码。浏览器端设置 `binaryType = 'arraybuffer'` 后用 `TextDecoder` 解码（`frontend/src/lib/realtime.ts` 的 `decodeServerFrame`）；外部/压测客户端需把收到的 `bytes` 按 UTF-8 解码后再 `JSON.parse`（`scripts/loadtest.py` 已适配）。
- **合帧**：每条连接的出站 writer 在队列已有积压时，会把已经在队列里的多条消息合并成一个 **JSON 数组帧** 一次发送：`[{...},{...},...]`，数组内保持原顺序；队列只有一条时仍发送单个 JSON 对象帧。**不引入等待窗口**（只取当下已经在队列中的消息），因此低负载延迟与之前一致，高负载时发送次数按批大小下降。
- 客户端必须同时接受**单对象帧**与**数组帧**，按键顺序逐条处理（`parseServerFrames`）；批量不超过 `WS_BATCH_MAX`（默认 64 条）且不超过 `WS_BATCH_MAX_BYTES`（默认 262144 字节，超限的那条顺延到下一帧）。
- 首帧在连接建立时若已有缓冲事件，可能为 `[sync.snapshot, 后续事件...]`；`sync.snapshot` 始终是数组的第一个元素。

### 事件信封

业务事件统一带：`type`、`seq`（全局单调递增，仅成功写入分配）、`epoch`（数据集版本）、`opId`（发起操作，REST 触发为 `null`）、`actorId`、以及各自的业务字段。

| `type` | 载荷 | 接收方 |
|---|---|---|
| `sync.snapshot` | `{epoch, seq, cards[], likedCardIds[], online[], meta:{total,updatedAt}}` | 连接建立后的第一帧 / `sync.request` 响应 |
| `card.created` | `{card, meta, seq, epoch, opId, actorId}` | 所有人（含操作者） |
| `card.updated` | `{card, meta, seq, epoch, opId, actorId}` | 所有人 |
| `card.moved` | `{id, x, y, updatedAt, meta, seq, epoch, opId, actorId}` | 所有人；`x/y` 为钳制后的最终值 |
| `card.like` | `{cardId, count, actorId, liked, meta, seq, epoch, opId}` | 所有人；各端按 `actorId === me` 决定是否更新自己的已赞态 |
| `presence.updated` | `{online: [{userId, nickname, avatar:{type,value,url}}], seq, epoch}` | 在线成员变化时（`seq` 为当前最新 wall seq，仅作参考，不占用新序号） |
| `user.updated` | `{userId, nickname, avatar:{type,value,url}, seq, epoch, actorId}` | 所有人；用户修改昵称/上传或重置头像时经 REST 资料接口触发广播。各端据此更新缓存卡片作者、在线名单与本人登录态；各实例同步刷新该用户在本机连接上的用户缓存，`presence:conn:*` 中该用户所有连接的 nickname/avatar 也一并重写（保留 TTL） |
| `op.ack` | `{opId, opType, result}` | **仅发起连接**；`result` 与该操作的广播事件同构（`card.created`/`card.updated`/`card.moved`/`card.like`） |
| `op.error` | `{opId, opType, code, message}` | **仅发起连接** |
| `error` | `{code, message}` | 未知消息类型等协议级错误 |
| `ping` / `pong` | `{type, ts?}` / `{type}` | 心跳 |

- `likedCardIds` 是“对当前查看者”的集合；广播里的 `card` 不含针对他人的已赞态，客户端以 `likedCardIds` + `card.like` 事件维护。
- 新建/编辑成功时 `meta.updatedAt` 为本次写入时间（`wall:updated_at`），`meta.total` 为当前卡片总数；点赞/拖动同样刷新 `updatedAt` 与 `total`。
- 广播事件（含操作者自己的回显）与 `op.ack` 的到达顺序不保证：`op.ack` 可能先到也可能后到。两者都是幂等的；客户端把本端发起的 `opId` 记为本地操作，回显/ack 的 `meta` 来源为「已保存」，其余远端事件为「已更新」。

示例：

```json
{"type":"card.create","opId":"3f0c...","x":900,"y":140,"contentHtml":"<b>你好</b>"}
{"type":"op.ack","opId":"3f0c...","opType":"card.create","result":{"type":"card.created","card":{...},"meta":{"total":11,"updatedAt":"2026-12-16T13:25:18Z"},"seq":42,"epoch":"...","opId":"3f0c...","actorId":1}}
{"type":"card.like","cardId":"seed-card-02","count":2,"actorId":1,"liked":true,"meta":{"total":11,"updatedAt":"..."},"seq":43,"epoch":"...","opId":"..."}
```

## 4. 写路径与一致性

```
WS 帧 → 校验（opType/opId/会话/opId 幂等）→ MySQL 事务（card_service，含权限/校验/限流/行锁）
      → INCR wall:seq + 读取 epoch → PUBLISH wall:events
      → 所有实例（含发起实例）订阅端收到 → 各自扇出本地连接（排序队列）
      → 发起连接另收 op.ack / op.error（不经过本地直发，避免顺序分叉）
```

- **服务端是唯一真相**：先提交事务，成功后才分配 `seq` 并发布；事件携带落库后的最终值（净化后的 HTML、钳制后的坐标、最终赞数）。
- **跨实例**：写实例只 `PUBLISH wall:events`；每个实例的后台订阅任务收到后向本地连接扇出。`presence` 同理：连接建立/断开时 `PUBLISH wall:presence`，各实例重算在线名单并广播 `presence.updated`。
- **快照与事件对齐**：`sync.snapshot` 先读 `epoch` 与 `seq`（S0），再查数据库；因此任何 `seq <= S0` 的事件都已体现在快照里，任何 `seq > S0` 的事件客户端都会在快照之后（或重放缓冲）应用。事件按 `id + updatedAt`（卡片类）或 `count`（点赞）幂等覆盖。
- **客户端 seq/epoch 检查**：`seq <= lastSeq` 丢弃；`seq > lastSeq + 1` 或 `epoch` 变化 → 暂停应用并发送 `sync.request`，期间到达的业务事件先排队；收到快照后整表替换、重置 `lastSeq/epoch`，再按序补应用队列里 `seq > 快照 seq` 的事件。
- **重连**：客户端断线按 `0.5s → 1s → 2s → 4s → 5s`（+ ≤20% 抖动）指数退避重连；每次连接成功服务端都先发 `sync.snapshot`，客户端整表替换，丢弃离线期间旧状态与未确认的乐观操作（未决 promise 直接 reject）。
- **数据集重置**：`python -m app.seed --reset` 会轮换 `wall:epoch` 并清空 `wall:seq`；客户端收到新 epoch 事件时触发快照对齐。

## 5. 在线状态（Presence）

- 每个已登录连接写 `presence:conn:{connId} = {userId, nickname, avatar:{type,value,url}, ts}`，TTL 30s；心跳任务每 10s `EXPIRE` 续期；连接断开立即删除并广播。
- 在线列表按 `userId` 去重（同一用户多标签页算一人），按最早连接时间排序；**游客不写入 presence**。
- 兜底对账：每个实例每 5s 重新计算在线名单，若与上次广播不同则广播 `presence.updated`（覆盖实例崩溃来不及删除、key 到期自动消失的情况）。
- 实例重启/被 `docker stop` 时：原本连在该实例上的客户端自动重连（Nginx 会路由到存活实例）并收到新快照；若客户端自身断网（浏览器离线），重连失败期间显示「连接已断开，正在重连…」，恢复后自动补齐期间他人操作。

## 6. REST 写接口（M2 兼容）与资料接口

`POST /api/cards`、`PATCH /api/cards/{id}`、`POST /api/cards/{id}/move`、`POST /api/cards/{id}/like` 保留用于联调/自动化测试；它们与 WS 共用 `card_service` 的校验、权限、限流与落库逻辑，成功后同样通过 `wall:events` 广播（`opId: null`），因此不会让已连接客户端失步。前端正常交互只用 `GET /api/cards`（可选兜底）与 `/ws`。

个人资料接口仅走 REST（不走 WS 写通道、不占用 `opId` 与写限流配额）：`PATCH /api/auth/profile {nickname}`、`POST /api/auth/avatar`（multipart `file`）、`DELETE /api/auth/avatar`。三者均要求登录，返回 `{user}`；昵称或头像实际发生变化时经 `wall:events` 广播 `user.updated`（与其他 `wall:events` 事件一样用 `INCR wall:seq` 分配新序号，客户端按 `seq`/`epoch` 顺序应用），并刷新该用户的 `presence:conn:*` 后触发 `wall:presence`。修改昵称/头像也会刷新本端与其他端缓存卡片的作者信息。头像文件位于 `/api/static/uploads/avatars/<uuid>.<ext>`（种子头像为 `/api/static/avatars/<hash>.png`）；替换/重置头像时旧上传文件被删除。资料接口错误（HTTP）：未登录 401 `UNAUTHENTICATED`；昵称或图片非法 400 `VALIDATION`（图片仅接受 PNG/JPEG/WebP，按魔数识别，不接受 SVG）；图片超过 `AVATAR_MAX_BYTES`（默认 2MB）返回 413 `FILE_TOO_LARGE`。

## 7. 错误码

| code | 场景 |
|---|---|
| `UNAUTHENTICATED` | 未登录发写操作 / 会话已失效 |
| `FORBIDDEN` | 改/拖他人卡片；给自己点赞 |
| `NOT_FOUND` | 卡片不存在 |
| `VALIDATION` | 参数缺失/非法、坐标非有限数、内容为空或超过 500 字、缺少 `opId` |
| `RATE_LIMITED` | 写限流 30 次/10 秒 |
| `CONFLICT` | 同一 `opId` 仍在处理中 |
| `INTERNAL` | 未预期服务端异常（不暴露堆栈） |
