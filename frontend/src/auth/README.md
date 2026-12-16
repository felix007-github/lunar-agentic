# 前端用户与会话

`auth/` 管理登录、注册、会话状态、业务路由守卫和账号管理界面。账号、密码哈希、会话撤销和数据归属由 Lunar API 的[用户模块](../../../services/lunar-api/docs/auth.md)负责；前端不会根据路由、localStorage 或菜单状态授予资源访问权。

## 装配与入口

`main.tsx` 按 `AppProviders`（Redux、AntD 主题）、`AuthProvider`、`RouterProvider` 的顺序装配。通用 `AppProviders` 不自行发起登录请求，产品入口显式接入认证。

| 入口 | 职责 |
| --- | --- |
| `AuthProvider.tsx`、`AuthContext.ts`、`useAuth.ts` | 当前身份、校验状态及登录／注册／退出操作 |
| `LoginPage.tsx`、`AuthStatus.tsx` | `/login` 登录／注册表单，以及可嵌入表单的会话校验、连接失败和重试提示 |
| `RequireAuth.tsx` | 保护业务路由，未登录时跳转并保留站内返回路径 |
| `safe-return.mjs` | 校验返回路径，拒绝外部地址、异常斜线和登录循环 |
| `AccountMenu.tsx`、`UserManagementPage.tsx` | 账号菜单退出；已登录用户可在 `/users` 查看账号和文档权限，管理员可新建账号、修改显示名称或密码、设置普通用户的文档权限以及启用或停用账号 |
| `auth-api.ts` | `/api/auth` 账号请求及错误转换 |
| `session-cache.ts` | 用户作用域的本地偏好键及旧会话偏好清理 |

登录页仅在 `GET /api/auth/status` 确认可公开注册后展示创建账号入口。生产环境由管理员开通账号，直接访问 `/login?mode=register` 会转回登录页并保留安全的返回路径。注册状态暂时无法确认时，已有账号仍可登录。

本地开发启动器可在空用户库预先初始化管理员。在本机 HTTP 的 Vite 开发页面，登录表单预填可修改的 `admin` / `Abc123`，注册表单保持空白。未初始化管理员且允许注册时，首个注册账号由后端原子分配为管理员并接收已有工作区。已有用户继续使用原凭据。后续账号的私有工作区从空开始，登录后可浏览共享 Data Bank。管理员可管理账号及共享资料，私有会话、引用结果与编辑工作区仍按账号隔离。角色与启用状态由服务端校验。默认凭据及开关见[后端本地初始化](../../../services/lunar-api/docs/auth.md#本地默认管理员)。

## 登录状态生命周期

首次装配先请求 `/api/auth/me`，没有有效会话时再读取注册状态。主工作台在侧栏账号区域显示校验状态或重试入口，Human Loop 使用独立提示。`RequireAuth` 确认会话后才挂载业务页面，未登录时跳转到 `/login?next=...`。登录后仅接受经过校验的同源站内返回路径；无法接受的地址回到文件中心。

登录、注册、续期和退出会等待本标签页上一条 Cookie 写入响应后再发送。浏览器支持 Web Locks 时也按同源标签页串行发送。请求失败不会堵塞后续操作。状态更新受校验代次限制，迟到的退出和旧 `/me` 结果不会覆盖较新的身份。

已登录页面在聚焦、重新可见和每分钟检查时核对身份；页面隐藏或 Cookie 写操作尚未结束时不发起这些后台检查，并且只采纳最新一次校验结果。后台校验遇到临时网络错误保留当前状态；明确的 401 才表示会话无效。首次校验失败则显示错误和重试入口，避免未经确认展示业务内容。

已登录的可见页面在收到真实的点击、键盘、输入或滚动操作时调用 `POST /api/auth/session/renew`，同一标签页最多每分钟发起一次。服务端从最近一次成功续期起计算空闲有效期，默认 24 小时。登录状态校验和编辑锁心跳不会续期。

支持 BroadcastChannel 时，账号变化通过 `lunar-account` 通道通知其他标签页。收到通知先清除旧身份并显示校验状态，再依据当前 Cookie 查询 `/me`；迟到的退出通知不能直接断言当前账号仍已退出。浏览器从 bfcache 恢复页面时，也先清除旧业务内容再验证会话。它们是界面同步机制，服务端仍对每个业务请求独立认证。

身份变化或会话失效会取消旧会话请求、重置 Redux、关闭 AntD／WT 旧提示，并切换本地偏好的用户归属。业务 Outlet 以用户 ID 为 key，切换账号后重新挂载。退出请求失败时保留当前身份并展示错误，不把本地界面切换当作服务端会话已经撤销。

## 请求与数据隔离

登录 Cookie 由服务端设置为 HttpOnly，前端不能读取或把令牌复制进 localStorage。默认请求走同源 `/api` 代理；Fetch 使用 `credentials: include`、`cache: no-store`，Axios 使用 `withCredentials`。部署时的允许来源与 Secure Cookie 设置见[后端用户说明](../../../services/lunar-api/README.md#用户与登录)。

业务传输复用 [`authenticated-fetch.mjs`](../services/authenticated-fetch.mjs) 和 [`http-client.ts`](../services/http-client.ts)：

- 会话级 AbortSignal 与调用方信号合并，账号变化时取消旧请求及仍在读取的 SSE。
- 请求捕获会话版本，旧会话的成功响应不能被当前会话接收；旧 Axios 401 不会使新账号退出。
- 当前会话业务请求的 401 通知 Provider 清空登录状态；403 保留身份并交由调用方呈现权限错误。
- 登录、注册、续期、退出及 `/auth/me` 走账号请求流程，由 Provider 协调状态，避免业务 401 通知与 Cookie 写入互相干扰。

仅取消传输不足以清理已经解析的结果。根 Redux 在 `auth/sessionCleared` 时重置，文件列表 reducer 校验 `requestId` 后才处理成功或失败；聊天状态也校验文档、会话及请求归属。新增异步状态不得让迟到结果在重置后恢复旧账号数据。

搜索会话选择和消息书签使用 `lunar-user:<用户 ID>:` 命名空间。退出或切换身份时清除旧会话选择及未分用户的遗留键，保留按用户划分的书签 ID 和通用布局偏好；这些键不保存聊天正文或认证令牌，也不代替服务端授权。复制私有文档、会话或下载链接不会切换数据归属；共享资料则由后端解析完整共享 ID 并校验当前登录身份。

Data Bank 的内容可供所有登录用户读取。前端按后端返回的能力展示管理操作，根据账号文档权限、资料的 `canEdit` 和当前编辑锁在 Human Loop 启用 HTML 编辑与保存。只有所属账号拥有 `canOpenPrivateWorkspace` 和该案例的私有聊天与 Run。账号切换后继续取消旧请求并清空列表状态。规则见[共享访问与管理权限](../../../docs/DATA_BANK.md#共享访问与管理权限)。

前端取消表示停止当前客户端读取，不保证服务器已启动的任务或远端模型调用停止；恢复、取消任务和文档保存仍遵循各业务接口约束。

## 验证

从仓库根目录使用现有测试入口：

```powershell
pnpm --dir frontend test:unit studio
pnpm --dir frontend test:browser citations
pnpm --dir frontend typecheck
pnpm --dir frontend build
```

`frontend/tests/auth-*.test.mjs` 覆盖 Provider 并发校验、Cookie 写队列、账号广播、失败与取消、返回路径、会话请求版本、本地偏好和 Redux 迟到响应。`citations` 浏览器回归使用真实 Cookie 验证注册、登录、退出、私有文件下载、跨用户资源拒绝及 API 重启后的会话恢复；它使用独立 PostgreSQL 测试库、随机 schema、隔离文件目录和受控模型，不操作真实工作区。数据库准备见[后端验证](../../../docs/development/services.md#验证)，完整前端测试范围见[统一前端](../../README.md#验证)。
