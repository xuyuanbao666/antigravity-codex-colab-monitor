# Colab Monitor 多账号预览版

基于原作者的 MIT 项目 v0.6.0；原版功能、许可证和 UI 资源保留。此分支增加独立账号授权、会话、额度记录以及具名 MCP 服务。

## 架构与边界

每个 profile 使用独立 MCP 工作进程、操作系统 keyring 命名空间、账号绑定及本地数据目录。默认根目录为 ~/.colab-monitor-multi/profiles/<profile>/。切换账号时显式选用对应的 MCP 服务或面板，不替换运行中的服务凭据。同一根目录下禁止重复绑定同一个 Google 账号，也不能把已绑定的 profile 改绑另一个账号。各账号额度独立；不自动轮换、不合并余额、不规避 Google 资源限制。登出前检查云端实例，避免正在计费的实例失去管理入口。

## 安装和授权

安装 Git、uv、Python 3.12+（uv 可管理 Python）和可用的 OS keyring。Windows 优先考虑 WSL2 或原生系统的安全凭据后端；本版本未在真实 Windows 环境测试。不要使用明文凭据存储后端。

```sh
git clone --branch multi-account-preview https://github.com/xuyuanbao666/antigravity-colab-monitor.git colab-monitor-multi
cd colab-monitor-multi
uv --directory server sync
uv --directory server run python profile_entry.py --profile personal --login
uv --directory server run python profile_entry.py --profile school --login
```

授权时请在 Google 网页选择相应账号，授权码仅输入本机终端。不要向 AI、他人或 GitHub 提供授权码、token、cookie。原版全局凭据不会被迁移。每个 profile 名称使用 1–32 个小写字母、数字、下划线或短横线；不同账号使用不同名称。

## Codex CLI

```sh
python configure_profiles.py personal school --register-codex
codex mcp list
```

重启 Codex，明确指定 colab-personal 或 colab-school 服务。例如：“只读查询 colab-personal 的 get_colab_status，不申请实例。” 账号余额分开查看。付费 GPU 操作前确认所选账号和成本。

## Antigravity

先备份原插件，关闭宿主，把本分支安装到插件目录，再在仓库根目录执行：

```sh
python configure_profiles.py personal school --write-antigravity
```

重启后，mcp_config.json 包含两个独立命名的 MCP 服务；调用所选服务的 open_colab_monitor 或 get_colab_status。每个面板有独立标题、resource URI 及 profile 标识。Antigravity 对多个 MCP App 入口的实际显示效果尚未验证；单页账号下拉切换和统一总览暂未实现。

## 注销和进程锁

一个 profile 同时仅允许一个本地 MCP 进程，避免多个宿主互相覆盖实例记录。如需在 Antigravity 和 Codex 中使用同一 profile，先关闭占用它的宿主。不同 profile 可以独立运行。

确认已保存输出、释放云端实例，并关闭占用该 profile 的 MCP 服务后：

```sh
uv --directory server run python profile_entry.py --profile school --logout
```

退出授权删除该 profile 的 token，但保留 Google 账号绑定。不要上传本地 profile 目录或系统凭据。

## 测试与限制

这是源码预览版，未完成真实 OAuth、GPU、Colab CLI 依赖版本与 MCP 宿主的端到端测试。请先对两个合法账号执行只读余额查询，检查邮箱、CU、运行实例是否正确区分，再经明确确认使用付费 GPU。遇到账号或凭据错误时请停止操作，而不是绕过校验。

保留上游的 MIT LICENSE。非 Google 官方产品。
