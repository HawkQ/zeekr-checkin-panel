# 极氪签到

极氪 App 自动签到工具，跑在自己电脑上，带一个本地 Web 面板。

- **定时签到**：每天在你设定的时间段内（如 `07:00–09:00`）随机挑一个时刻执行，
  第二天重新随机；跑完自动补领延迟入账的奖励
- **验证码登录**：手机号 + 短信验证码直接换取 Token，有效期约一年，不用抓包
- 多账号管理、实时日志、账号独立日志、领取趋势、签到热力图、执行记录

不依赖 Node.js，不需要青龙，也不需要手机常开。

> ⚠️ **非官方项目**，与极氪（Zeekr）无任何隶属或授权关系，仅供个人学习与自用。
>
> 🚫 **仅限管理你自己的账号**：禁止代签代挂、批量小号、二次打包或任何形式的收费分发。
> 本项目**不发布任何预编译产物**，你在别处看到的需要付费、需要卡密的「极氪签到工具」都不是本项目。
>
> ⚠️ **账号风险**：自动化调用可能触发平台风控，导致签到失败、奖励取消甚至**账号被限制或封禁**。
> 这类判定作者无法干预，也**不承担任何责任**，请自行评估后再决定是否使用。
>
> 使用前请完整阅读 [免责声明与使用须知](DISCLAIMER.md)。

![概览](docs/preview.png)

<details>
<summary>更多截图（账号独立日志 / 访问密钥）</summary>

![账号独立日志](docs/preview-account.png)

![访问密钥](docs/preview-login.png)

</details>

---

## 功能

| 模块 | 说明 |
| --- | --- |
| 账号管理 | 粘贴 `Bearer` Token 自动清洗（引号 / 空格 / 零宽字符 / 缺前缀），实时解析账号 ID、签发平台、剩余有效期；同账号自动去重 |
| 执行控制 | 三种模式：**全流程** / **只签到** / **只领取**；步数支持随机 15000-25000、固定值、自定义区间、跳过；可开「领取轮询」等延迟入账的奖励 |
| 实时日志 | 按等级着色（成功 / 警告 / 失败 / 明细），逐账号标注，跑完自动落库 |
| 图表 | 近 14 天碎片 / 能量球 / 极值 / 步数趋势，70 天签到热力图，累计统计卡片 |
| 执行记录 | 每次执行的结构化结果 + 完整日志，可回看任意一条 |
| 账号日志 | 侧栏账号右侧 ☰ → 该账号的独立执行记录与累计数据；批量执行时日志可按账号筛选 |
| 定时任务 | 每天在指定时间段内**随机挑一个时刻**执行（如 07:00–09:00），第二天重新随机；跑完后 N 分钟自动补领 |
| 主题 | 浅色 / 深色，跟随本地记忆 |

## 快速开始

需要 **Python 3.9+**。

```bash
git clone https://github.com/<your-name>/zeekr-checkin-panel.git
cd zeekr-checkin-panel
pip install -r requirements.txt
python app.py
```

> 已经下载好源码的，跳过 `git clone`，直接进入目录即可。

打开 <http://127.0.0.1:8000>，首次进入会让你设置一个访问密钥。

Windows 直接双击 `run.bat`（会自动装依赖）；macOS / Linux 用 `./run.sh`。

### 1. 添加账号（两种方式）

**方式 A · 手机号 + 短信验证码（推荐）**

「添加账号」→「手机号验证码」→ 填手机号 → 获取验证码 → 填码 → 登录并添加。
登录成功后会自动解析账号 ID、写入 Token，并做一次 `/user/info/query` 自检。

> 登录走的是**微信小程序身份**（`toc_mini_zeekrlife`）：手机号 RSA 加密后发码，
> 验证码换 JWT，有效期约一年。小程序和 App 是并存的两种入口，不会把手机上的 App 顶下线。
> Token 只保存在本机，签到用的仍是 H5 身份，两者互不影响。

**方式 B · 粘贴 Token**

在手机上抓包极氪 App 的请求头 `Authorization`，复制完整的 `Bearer eyJ...` 三段式 JWT，
粘进「粘贴 Token」页签。

> Token 里有 `accountId` 和 `lastLoginDeviceId`，缺少设备 ID 的 Token 无法签到。
> 粘贴时面板会即时解析并提示，解析不出来就是没复制全。

### 2. 执行

选中账号 → 点「执行选中账号」或「一键全部执行」。日志实时滚动，结束后写入执行记录。

### 3. 定时（可选）

「定时与设置」里打开开关，选一个时间段（例如 `07:00 ~ 09:00`），面板每天会在这个窗口内
**随机挑一个时刻**执行，第二天重新随机 —— 不会每天固定在同一分钟。
主任务跑完后 N 分钟（默认 10）再自动补领一次，收延迟入账的奖励。

侧栏会显示「下次 12-03 08:32」。**面板需要保持运行**，定时才会触发。

### 4. WxPusher 通知（可选）

按 [WxPusher 极简推送文档](https://wxpusher.zjiecode.com/docs/#/README?id=spt) 获取 SPT。在「定时与设置」中填入 SPT，点「测试推送」并确认手机收到消息。打开「WxPusher 结果通知」并保存后，手动执行、定时签到和自动补领各自在结束时发送一条汇总，包含模式、账号显示名和执行结果。已跳过的账号不计入汇总。

测试推送可以在保存前使用。关闭开关会停发结果通知，已保存的 SPT 留在本地数据库中。推送发送失败会显示在任务日志中，执行记录仍按原结果保存。

## 公网 / 局域网部署

> ⚠️ **公网部署提示**
> 服务自身只提供**明文 HTTP**，没有内置 TLS。若要暴露到公网，请务必置于 **HTTPS 反向代理**
> 之后（Nginx / Caddy 等）并配置**访问限流**；仅在本机或私有网络使用时可以直接运行。

开放之前先确认三件事：

1. **访问密钥够强**：首次进入时设置，至少 12 位，别用日期、手机号、`admin`、`123456`；
2. **不做端口转发**：默认只监听 `127.0.0.1`，不要在路由器上把 8000 映射出去；
3. **必须 HTTPS**：明文传输时，访问密钥和会话都可能被中间人截获。

### 对外开放启动

```bash
HOST=0.0.0.0 PORT=8000 COOKIE_SECURE=1 python app.py
```

| 变量 | 作用 |
| --- | --- |
| `HOST=0.0.0.0` | 监听所有网卡（默认 `127.0.0.1`，只允许本机） |
| `PORT` | 端口，默认 `8000` |
| `COOKIE_SECURE=1` | 会话 Cookie 只在 HTTPS 下发送，**配好反代后再开**，否则登录会失败 |

### Nginx 反向代理示例

```nginx
limit_req_zone $binary_remote_addr zone=zeekr:10m rate=5r/s;

server {
    listen 443 ssl http2;
    server_name zeekr.example.com;

    ssl_certificate     /etc/letsencrypt/live/zeekr.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/zeekr.example.com/privkey.pem;

    location / {
        limit_req zone=zeekr burst=10 nodelay;
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }
}
```

### Caddy 反向代理示例（自动申请证书）

```
zeekr.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

> 反代之后，服务看到的来源 IP 会变成 `127.0.0.1`，防爆破计数会按这个 IP 累积。
> 所以公网场景建议在**反代层**再做一次限流（即上面的 `limit_req`）。

### 不想折腾 HTTPS 的最省事做法

**别开公网**，用 SSH 隧道：

```bash
ssh -L 8000:127.0.0.1:8000 你的服务器
```

然后在本机打开 `http://127.0.0.1:8000`。流量走 SSH 加密，服务器上不需要暴露任何端口，
也不需要证书。

## 目录结构

```
zeekr-panel/
├── app.py                  Flask 服务 + 路由 + 定时调度
├── zeekr/
│   ├── crypto.py           签名 / base64 / 步数加密 / Token 清洗与解析
│   ├── net.py              最小 HTTP 层（urllib，无第三方依赖）
│   ├── core.py             签到全流程（签到→步数→任务→领取）
│   ├── store.py            SQLite：账号 / 执行记录 / 设置
│   └── runner.py           后台任务 + 日志缓冲
├── templates/index.html    面板页面
├── static/css/style.css
├── static/js/app.js
├── docs/                   截图
├── data/zeekr.db           运行时生成，账号与记录都在这里（**不要提交**）
├── LICENSE / NOTICE
├── DISCLAIMER.md / SECURITY.md
└── requirements.txt        只依赖 flask
```

## 接口一览

全流程由下面这些接口串起来（字段以实际抓包为准，接口随时可能变更）：

| 动作 | 接口 |
| --- | --- |
| 签到 | `POST /zeekrlife-mp-val/toc/v1/zgreen/center` |
| 步数 | `POST /zeekrlife-mp-val/v1/walkData/initDayWalkData` |
| 任务列表 | `POST /zeekrlife-mp-mkt/open/v1/taskProgress/taskMsg` |
| 阅读文章 | `GET /zeekrlife-bbs-theme/v1/invitation/pub/detail?id=` |
| 广场列表 / 点赞 | `GET /zeekrlife-bbs-theme/v1/invitation/pub/list`、`POST .../clicks/fabulous` |
| 可领取查询 | `POST /zeekrlife-mp-val/v1/carEnergy/getUncollectedBallsPageNew` |
| 碎片批量领取 | `POST /zeekrlife-mp-mkt/toc/v1/apply/batchApply` |
| 七日奖励 | `POST /zeekrlife-mp-mkt/toc/v1/applyV2/apply` |
| 能量球 / 极值 | `POST .../carEnergy/collectedAllEnergy`、`.../collectIntegralZeekrBalls` |

两个关键算法：

```
x_ca_sign  = sha1( sorted([SECRET, nonce, timestamp]).join("") )
stepSecret = base64 x6 ( f"{steps}_salt" )
```

领取顺序是「能量球 → 极值 → 碎片 → 七日奖励」——顺序不能反：能量球入账会让
「减碳 2000g」达标，进而生成新的碎片。每项最多重试 3 次，且只有真的领到才记为已领。

### 登录链路（手机号 + 验证码，微信小程序身份）

| 步骤 | 接口 | 关键点 |
| --- | --- | --- |
| 公钥 | `GET /zeekrlife-app-user/v1/user/pub/secretConfig` | 公开接口，返回 RSA-1024 公钥（DER/base64） |
| 发码 | `POST /zeekrlife-app-user/v1/user/pub/sms/authCode` | body 只有 `{"mobile": <RSA 密文>}` |
| 登录 | `POST /zeekrlife-app-user/v1/user/pub/login/mobile` | `mobile` 是**明文**，且必须带 `businessType` / `paramId` / `channel: 1` |

登录请求体（取自小程序真实抓包）：

```json
{"mobile":"13800138000","smsCode":"1234","businessType":"830004","paramId":"…",
 "regionCode":"+86","channel":1,"deviceId":"…","deviceName":"zeekrMini-microsoft","ip":"0.0.0.0"}
```

几个容易踩的坑：

1. **发码加密、登录不加密**：同一个 `mobile` 字段，两个接口要求不同；
2. **`channel` 必须是 1**（填 2 是 App 通道的值，会被判未授权）；
3. 少了 `businessType` / `paramId`，服务端返回的不是"验证码错误"，而是
   **"未授权此应用登录"** —— 很容易误判成签名或权限问题；
4. **H5 身份发码能通、登录会被拒**（同样报"未授权此应用登录"），只有小程序身份放行；
5. 小程序与 App 是并存的两种入口，登录不会把手机上的 App 顶下线；Token 有效期约一年。

#### 三种客户端身份对照

| | 小程序（登录采用） | H5（签到采用） | Android App |
| --- | --- | --- | --- |
| `app_code` | `toc_mini_zeekrlife` | `toc_h5_green_zeekrapp` | `toc_android_zeekrapp` |
| `app_type` / `platform` | `mini` / `MINI` | `h5` / — | `android` / `ANDROID` |
| 发码 | POST + RSA 密文 | GET + 明文 | GET + 明文 |
| 登录 | ✅ 放行 | ❌ 未授权此应用登录 | ✅ 但可能顶掉手机 App |
| 签名 key | `H5-SIGN-SECRET-KEY` | `H5-SIGN-SECRET-KEY` | `APP-SIGN-SECRET-KEY` |

三套身份共用同一套签名算法（拿小程序抓包实测 `sha1(sorted([secret,nonce,ts]))`
与其 `x_ca_sign` 逐位一致），网关只按 `app_code` 把请求分流到不同服务。
所以本项目：**登录用小程序身份、签到时身份跟随 Token 的签发平台**。

#### ⚠️ 关键：签到接口要求「身份与 Token 同源」

实测：拿同一个**小程序签发的 Token** 打不同服务，结果完全不同 ——

| 服务 | 接口 | H5 头 | 小程序头 | App 头 |
| --- | --- | --- | --- | --- |
| `zeekrlife-mp-mkt` | 任务列表 | ✅ 000000 | ✅ 000000 | ✅ 000000 |
| `zeekrlife-mp-val` | 签到 / 可领取 | ❌ 000009 登录已失效 | ✅ 000000 | ❌ 000009 |

也就是说 `mp-val` 会校验「Token 签发平台 == 请求声明的客户端」，
用 H5 头去打小程序 Token，报的不是权限错误而是**"登录已失效"**，很容易误判成 Token 过期。

`core.py` 因此改成跟随 JWT 里的 `accountLoginInfoDTO.platform`：
`MINI` → 小程序头，其余 → H5 头（原有行为）。日志里会显示「身份: 小程序 / H5」。

### 没有实现的部分

- 原生 App 专属的请求头与页面行为上报（当前只用 H5 / 小程序两种身份）
- 自定义 App 版本号覆盖（面板会自动查一次版本号并缓存 6 小时）

## 常见问题

**提示「认证失败」**
Token 过期、被撤销，或签发平台与请求不匹配。重新抓一次 Token 即可，不要只看声明到期日。

**「JWT 里没有设备 ID」**
Token 复制不完整，`Bearer eyJ...` 必须三段齐全。

**一直是 `⏳ 步行3000步`**
这项要靠当天真实走路 / 开车产生数据，脚本能做的只是把步数报上去。

**碎片还有没领的**
开「领取轮询」再跑一次 `只领取`；或者等 10 分钟后的补领任务（如果开了定时）。

**定时没触发**
面板进程退出了、或时间格式不是 `HH:MM`、或填的不是北京时间。

## 安全

| 项目 | 做法 |
| --- | --- |
| 访问密钥 | 首次打开设置；PBKDF2-SHA256（12 万次迭代）+ 随机盐存储，明文不落盘、不回显 |
| 防爆破 | 失败计数**落库**（重启不清零），第 5 次起 60s → 300s → 900s → 1800s → 1h 递增锁定；每次校验固定 350ms 延迟 |
| CSRF | 所有写接口要求 `X-Requested-With: fetch`，且 `Origin`/`Referer` 必须与当前 Host 一致；跨站表单无法伪造自定义头 |
| 注入 | SQL 全部参数化；所有输入按类型收敛并截断（名称 40 字、Token 4096、手机号纯数字…） |
| 大包 | 请求体上限 512KB，超出直接 413 |
| 响应头 | CSP（禁止内联脚本/样式）、`X-Frame-Options: DENY`、`nosniff`、`no-referrer`、`Permissions-Policy` |
| 会话 | Cookie HttpOnly + SameSite=Lax，30 天绝对有效期；登录时清空会话防固定 |
| Token | **只在服务端**：接口只返回「是否有效 + 到期时间」，不下发任何 Token 片段，日志里也不会出现 |

默认只监听 `127.0.0.1`。对外开放的完整做法（含 `HOST` / `COOKIE_SECURE` 与反代示例）
见 [公网 / 局域网部署](#公网--局域网部署)。

忘记访问密钥：删除 `data/zeekr.db` 里 `kv` 表的 `access_salt`、`access_digest` 两条记录
（或直接从备份恢复），重启后重新设置。

安全设计细节与漏洞报告方式见 [SECURITY.md](SECURITY.md)。**不要在公开 Issue 里贴 Token 或日志原文。**

## 免责声明

本项目是**个人开发的非官方工具**，与极氪（Zeekr）及其关联公司**没有任何隶属、合作或授权关系**。

- 仅使用**你自己的账号**与**你自己获得的凭据**；不收集、不上传、不内置任何人的账号信息；
- 调用的接口**不是公开 API**，随时可能变更或失效，不承诺任何签到结果；
- 自动化操作可能与平台协议存在冲突，**是否使用及由此产生的后果由你自行承担**；
- **账号可能被限制或封禁**：平台的风控判定作者无法预知也无法干预，因此**不承担任何赔偿责任**，
  详见 [账号风险与封号](DISCLAIMER.md#4-账号风险与封号)；
- **禁止**代签代挂、批量养号、售卖、二次打包或任何违法用途，也禁止处理他人账号；
- **只以源码发布**，没有 exe / 安装包 / Docker 镜像 / Release 附件——需要付费或卡密的「版本」都不是本项目；
- 按「现状」提供，不附带任何担保；作者保留随时停止维护或归档仓库的权利。

完整条款见 [DISCLAIMER.md](DISCLAIMER.md)。

## 许可证

本项目采用 [MIT License](LICENSE) 开源协议。

- 允许任意使用、复制、修改、合并、发布、分发、再授权及销售
- 再分发（源码或二进制形式）时，请保留本项目的 MIT 版权声明与许可声明，
  并在 README 或 NOTICE 中注明原始出处：
  `https://github.com/yixunwl/zeekr-checkin-panel`
- 本项目**不授予**任何上游（极氪 / Zeekr）接口或服务的任何权利；
  使用者仍需自行遵守上游服务条款与所在地法律法规
- 作者不为任何第三方分发版本提供支持、更新承诺或安全保证

版权归属与第三方权利说明见 [NOTICE](NOTICE)。

## 贡献

欢迎提 Issue 反馈问题、提 PR 改进实现。提交前请注意：

- 不要提交 `data/` 目录、任何真实 Token、手机号或截图中的个人信息；
- 涉及接口变更时，请附上脱敏后的请求/响应片段；
- 保持「零额外依赖」的倾向，新增依赖需说明理由。
