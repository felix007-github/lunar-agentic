# 单团队内网试点

浏览器通过一个内网 HTTPS 域名访问站点。TLS 入口提供 React 静态文件，将 `/api` 请求原样转给本机 Lunar API。API 继续访问本机 Lunar AI 和原 PostgreSQL。两项业务服务分别运行在 `127.0.0.1:8000` 与 `127.0.0.1:8100`，浏览器只访问 HTTPS 入口。

## 选定域名和证书

为试点站点配置内网 DNS，并准备与域名一致、试点设备已信任的 TLS 证书和证书链。下文以 `https://lunar.intra.example` 为例。API 和代理使用同一公开来源，填写协议、域名以及非默认端口，省略路径和尾斜杠。

在 `services/lunar-api/.env` 中配置：

```dotenv
LUNAR_PUBLIC_ORIGIN=https://lunar.intra.example
AUTH_COOKIE_SECURE=true
AUTH_LOCAL_ADMIN=false
LUNAR_AI_URL=http://127.0.0.1:8100
```

现有实例沿用原来的 `DATABASE_URL`、`DATABASE_SCHEMA_PREFIX` 和 `DATA_DIR`，保留已有账号、会话记录和资料归属。用户首次访问新域名时需要登录。设置公开来源后，Cookie 自动使用 `Secure`，显式配置 `AUTH_COOKIE_SECURE=false` 会拒绝启动。生产模式关闭公开注册，也禁止启用开发默认管理员。如果现有管理员仍使用开发默认密码，先在当前环境中登录并修改密码。

## 构建与启动

在仓库根目录使用锁文件安装依赖。前端生产构建设置同源 API 前缀，清理部署环境中仍指向开发地址的 `VITE_CORE_API_URL` 和 `VITE_LEGAL_API_URL` 覆盖值。

```powershell
uv sync --locked --directory services/lunar-ai --no-dev
uv sync --locked --directory services/lunar-api --no-dev
pnpm --dir frontend install --frozen-lockfile
$env:VITE_API_URL = '/api'
pnpm --dir frontend build
```

在两个独立进程中启动现有服务，生产运行各使用一个实例。由部署主机的进程管理器负责常驻运行。

```powershell
uv run --locked --no-dev --directory services/lunar-ai lunar-ai
uv run --locked --no-dev --directory services/lunar-api lunar-api
```

使用同机 TLS 代理提供 `frontend/dist`，并转发 `/api`、`/health` 和 API 文档路径。代理应保留浏览器的 `Host`、`Origin` 和请求路径，从实际连接生成 `X-Forwarded-Proto` 与客户端地址。API 仅信任本机代理的转发信息，生产写请求校验完整 HTTPS 来源。代理需为前端深链接回退到 `index.html`，并及时转发 API 的 SSE 响应。示例适用于直接接收客户端请求的同机边缘代理。 [Caddy 反向代理说明](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy)

如使用 Caddy，部署账号读取的证书与私钥应保存在仓库外。以下命令从仓库根目录校验并运行 [示例配置](Caddyfile)：

```powershell
$env:LUNAR_PUBLIC_ORIGIN = 'https://lunar.intra.example'
$env:LUNAR_TLS_CERT = 'C:/lunar-tls/fullchain.pem'
$env:LUNAR_TLS_KEY = 'C:/lunar-tls/privkey.pem'
$env:LUNAR_WEB_ROOT = (Resolve-Path frontend/dist).Path
caddy validate --config docs/deployment/Caddyfile --adapter caddyfile
caddy run --config docs/deployment/Caddyfile --adapter caddyfile
```

客户端网络仅开放 HTTPS 入口，将 API、AI 和数据库端口留在内网服务边界。API 进程仍可用本机 `http://127.0.0.1:8000/health` 探测。

## 开通账号

已有管理员可直接使用原账号登录。空账号库由部署人员在目标 API 配置下初始化首位管理员。命令输入并确认不回显的密码，沿用原工作区。已有账号时保留原账号和权限。

```powershell
uv run --locked --no-dev --directory services/lunar-api lunar-api --init-admin pilot-admin
```

管理员登录后，在「用户管理」为团队成员创建账号。用户通过同一个 HTTPS 域名登录，按需授予文档编辑权限。已登录用户可访问试点的共享 Data Bank，私有对话、运行记录和编辑工作区仍按账号隔离。

## 现场验收

1. 从试点设备打开域名并刷新资料库及文档深链接，确认 TLS 证书受信任、页面加载和静态资源正常。
2. 确认登录页只提供登录。通过原注册接口发起注册时，API 返回 `403`。管理员在「用户管理」开通并测试一个普通账号。
3. 使用获授权的试点资料验证上传、共享查询、下载、编辑锁、保存以及问答 SSE，确认跨账号仍只显示各自的私有历史。

会话和管理权限见 [Auth](../../services/lunar-api/docs/auth.md)。独立数据库和文件根的验收配置见 [后端开发](../development/services.md#配置与数据)。
