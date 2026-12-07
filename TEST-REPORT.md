# 小茶灵远程六灯 V0.1.1 验收记录

## 真实运行

- Chrome 打开了 8877 的原版页面，显示六个任务位。原服务的临时口令只存在于原启动窗口。未读到已鉴权的原实例，保留其运行状态。
- 本机 Codex CLI 0.144.1 可执行，并报告 CLI 已使用 ChatGPT 登录。当前受限执行环境从这个用户配置启动 App Server 时遇到本地访问权限问题。将状态数据库落在项目内后复测，登录配置的独立进程仍在握手阶段退出。
- 使用空白测试配置启动同一真实 Codex CLI，成功初始化并创建临时会话。给该会话发送“请只回复：小茶灵六灯测试通过”。模型请求在当前环境中断，随后收到了真实 failed 事件。
- 8878 是短时验证新版启动的独立端口。新版成功绑定该端口，Chrome 从桌面侧访问超时。此端口不作交付入口。
- Tailscale CLI 已安装。执行环境无法访问 Tailscale 的本地管道，未读到在线状态，也未操作手机。生产入口仍为 8877。18765 及其他项目未参与本次测试启动。

| 灯态 | 观察记录 |
| --- | --- |
| 空闲 | 真实 thread/start 返回 idle，状态映射为灰灯 |
| 执行 | 真实 thread/status/changed active、turn/started，状态映射为蓝灯 |
| 完成 | completed 映射与指定输出检查已有回归，真实指定回复尚未取得 |
| 待审批 | 审批详情、拒绝、断线清除及重复提交已有协议回归，真实请求未触发 |
| 错误 | 真实 turn/completed 携带 failed，状态映射为红灯 |
| 离线／未知 | 停止真实 App Server 后桥接层显示断开。网页断网、过时响应和恢复由前端回归验证 |

## 回归

- 7 项桥接与状态检查、6 项进程内 HTTP 和配对检查、3 项前端状态检查通过。原版还包含 4 项需要 TCP 回环客户端的测试，当前执行环境返回 Windows 10013，相关鉴权与提交场景另通过内存传输验证。
- 相同任务位的发送请求携带版本号，可在该轮快速结束后继续拦截重放。同一任务位的创建请求串行执行。审批在连接中断或对应轮次结束后清理。
- 本机配对凭据一次有效并限时使用。临时访问口令由服务生成，页面以请求头提交，日志不打印完整地址或请求体。服务重启后需要重新配对。
- 新版通过单一服务实例向本机和已核实的 Tailscale IPv4 提供同一状态。Windows 防火墙与 tailnet 访问权限需要在真机检查。

## 方案比较

| 产品 | 已公开的能力 | 对六灯的启发 |
| --- | --- | --- |
| ChatGPT 手机版 Codex | 连接 Windows 主机，继续项目，收进展和处理审批。按账号和版本开放 | 需要续接已有桌面会话时可优先用官方入口。六灯保留自己的独立会话看板。 |
| Happy | 手机可继续同一会话，支持端到端加密同步 | 连接状态值得与任务状态分开显示。 |
| HAPI | 手机可处理审批，Web/PWA 支持配对流程，可自托管。共享 Codex 会话要求 CLI 0.154.0+ | 借鉴配对和同一任务视图。本机 CLI 为 0.144.1，六灯当前使用独立 App Server。 |

来源：[Codex on mobile](https://learn.chatgpt.com/docs/mobile) · [Happy](https://github.com/slopus/happy) · [HAPI](https://github.com/tiann/hapi) · [Codex App Server](https://developers.openai.com/codex/app-server/) · [Tailscale Serve](https://tailscale.com/docs/reference/tailscale-cli/serve)
