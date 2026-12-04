# Colab Monitor 多账号预览版

基于原作者的 MIT 项目 v0.6.0；原版功能、许可证和 UI 资源保留。此分支增加独立账号授权、会话、额度记录以及具名 MCP 服务。

## 架构与边界

每个 profile 使用独立 MCP 工作进程、操作系统 keyring 命名空间、账号绑定及本地数据目录。默认根目录为 ~/.colab-monitor-multi/profiles/<profile>/。切换账号时显式选用对应的 MCP 服务或面板，不替换运行中的服务凭据。同一根目录下禁止重复绑定同一个 Google 账号，也不能把已绑定的 profile 改绑另一个账号。各账号额度独立；不自动轮换、不合并余额、不规避 Google 资源限制。登出前检查云端实例，避免正在计费的实例失去管理入口。

## 安装和授权

安装 Git、uv、Python 3.12+（uv 可管理 Python）和可用的 OS keyring。原生 Windows 可使用 Windows 凭据管理器。不要使用明文凭据存储后端。

```sh
git clone https://github.com/xuyuanbao666/antigravity-codex-colab-monitor.git colab-monitor-multi
cd colab-monitor-multi
uv --directory server sync
uv --directory server run python profile_entry.py --profile personal --login
uv --directory server run python profile_entry.py --profile school --login
```

授权时请在 Google 网页选择相应账号，授权码仅输入本机终端。不要向 AI、他人或 GitHub 提供授权码、token、cookie。原版全局凭据不会被迁移。每个 profile 名称使用 1–32 个小写字母、数字、下划线或短横线；不同账号使用不同名称。

## Codex 桌面版和 CLI

先在本机终端为两个 profile 完成授权，再从项目根目录注册服务。Codex 桌面版和 CLI 共用这份 MCP 配置。

```sh
python configure_profiles.py personal school --register-codex
codex mcp list
```

重启 Codex 后，在聊天里指定服务，例如「分别用 `colab-personal` 和 `colab-school` 调用 `get_colab_status`，只查询余额和实例」。聊天可以直接调用 MCP 工具，图形面板需要宿主支持 MCP Apps。

如果 `uv` 不在桌面应用的 `PATH` 中，或想指定数据位置，可以使用已经装好依赖的 Python 和绝对路径。以下是 Windows PowerShell 示例：

```powershell
$python = (Resolve-Path '.\server\.venv\Scripts\python.exe').Path
$dataRoot = 'H:\Colab Monitor Data\codex'
& $python .\server\profile_entry.py --profile personal --data-root $dataRoot --login
& $python .\server\profile_entry.py --profile school --data-root $dataRoot --login
& $python .\configure_profiles.py personal school --register-codex --python $python --data-root $dataRoot
```

终端登录和注册要使用同一个数据根目录。若要让 Codex 和 Antigravity 同时运行，请为它们指定不同的数据根目录，并在各自的 profile 中完成授权。Google 账号的 CU 和云端实例仍由该账号共享。

## Antigravity

先备份原插件，关闭宿主，把本分支安装到插件目录，再在仓库根目录执行：

```sh
python configure_profiles.py personal school --write-antigravity
```

配置文件会包含两个独立命名的 MCP 服务。重启后，可在 Antigravity 中打开对应的面板，或调用所选服务的 `open_colab_monitor` 和 `get_colab_status`。每个面板有独立标题、resource URI 及 profile 标识。

在任一 Colab Monitor 面板中点击「添加账号配置」，输入一个自定义名称（例如 `work`）并添加。名称以小写字母或数字开头，可以包含连字符和下划线，最多 32 个字符。支持工具变更订阅的 Antigravity 会在侧栏即时显示 `Colab Monitor [work]`，打开新面板即可单独授权。插件也会把新入口写入 `mcp_config.json`，为下次启动保留。需要更多账号时可重复添加。

要移除入口，先打开另一个账号的面板，在「账号配置」中找到目标并点击「移除入口」，再确认。支持 MCP 工具变更订阅的 Antigravity 会自动更新侧栏。Google 授权、账号数据和云端实例会保留，重新添加同名入口即可继续使用该配置。

手动维护 `mcp_config.json` 时，每个 Colab MCP 服务的 `env` 需要设置 `COLAB_MONITOR_ANTIGRAVITY_CONFIG`，指向这份插件配置文件。项目生成的配置会自动设置该项。

## 注销和进程锁

同一数据根目录下，一个 profile 同时仅允许一个本地 MCP 进程，避免多个宿主互相覆盖实例记录。终端授权前，先关闭或停用占用该 profile 的 MCP 服务。不同 profile 可以独立运行。

确认已保存输出、释放云端实例，并关闭占用该 profile 的 MCP 服务后：

```sh
uv --directory server run python profile_entry.py --profile school --logout
```

使用自定义数据根目录时，注销也要传入同一个 `--data-root`。退出授权删除该 profile 的 token，保留 Google 账号绑定。不要上传本地 profile 目录或系统凭据。

## 测试与限制

这是源码预览版。Windows 已验证两个 MCP 进程能分别启动，真实 OAuth 与 GPU 任务尚未完成端到端测试。授权后可先对两个账号执行只读状态查询，核对邮箱、CU 和运行实例。

保留上游的 MIT LICENSE。非 Google 官方产品。
