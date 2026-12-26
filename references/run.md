# 知光工具与参数

本地单次调用不需要注册服务器。脚本使用 Python 3.8 或更高版本和标准库。原生复测另外需要安装 pythonnet、OpticStudio 和可用许可。默认不改宿主配置，不监听网络，不在后台监控。目录若改变，请替换示例路径，先确认选中的是用户要求的工程。

## PowerShell 快速调用

```powershell
# 从知光技能根目录执行
$py = (Get-Command python -CommandType Application | Select-Object -First 1).Source
$run = (Resolve-Path -LiteralPath './scripts/rayloom.py').Path
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
& $py -I -B -S ./scripts/selftest.py
& $py -I -B -S $run list
'{"passed":7,"trials":10}' | & $py -I -B -S $run mcp wilson
```

`mcp` 会启动一次本地进程并验证初始化、列工具、调用和回传。`call` 用于直接复现数值。两者都可改用 `--input 绝对路径.json` 读取参数。`list` 显示实际可用的工具和 JSON Schema。路径参数在子命令之前。输出为 JSON，CLI 非零退出时看错误流。即使退出码为零，也要查看 status、alerts、evidence 和作用范围。`scripts/selftest.py` 支持基础自检，传入 `--project <本地证据目录>` 可额外核对用户提供的 monitor.lock.json 清单。自检不启动 Zemax。

## 可选的常驻客户端连接

其他 MCP 客户端可用 stdio。仅在用户确需长期连接时再配置。对应 Codex TOML 示例仅启用五个纯计算工具。

```toml
[mcp_servers.rayloom]
command = 'python'
args = ['-I','-B','-S','<SKILL_DIR>/scripts/rayloom.py','serve']
```

将 `<SKILL_DIR>` 替换为技能的绝对路径。若客户端无法解析 `python`，填入受信任的 Python 可执行文件绝对路径。如需工程工具，在 `serve` 前加入 `'--project','指定本地项目绝对路径'`。进程只能读取该目录下的证据，使用相对路径和正斜线，不接受上级路径、链接或压缩包。单文件上限 32 MiB，合计 512 MiB。只绑定必要目录。若要原生复测，在启动参数中另行指定 `--native-model` 与单个可信模型的绝对路径。该工具不接受客户端替换文件或执行命令。原生工具会占用许可证，优先按次调用，详见[独立原生复测](zos.md)。

实现 [MCP 生命周期](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle)、[stdio](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports) 和[工具接口](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) 的同步子集。每行一条 UTF-8 JSON-RPC，最大 2 MiB。支持 2025-11-25、2025-06-18、2025-03-26、2024-11-05 的共用工具接口。没有远程 HTTP、任务队列、资源浏览或任意文件写入。外部客户端请测试其协议协商与超时配置。

## 五个纯计算工具

- `preflight` 使用物方 NA、物方全直径和顶点 WD。无限远校正，空气平行段、理想管镜、无渐晕圆瞳。倍率绝对值为管镜焦距除以物镜有效焦距。正弦条件瞳径和反向边场角只用于起点。物方非相干截止频率 2NA/λ 不等于暗场检出尺寸。
- `trace_bundle` 的坐标、折射率、采样及[平面测试](trace.md)。
- `audit_surface` 的面型、单位、[非球面偏离和加工限制](surface.md)。
- `darkfield_clearance` 用入射角减去光束半发散角得 α。每个轮廓点的垂直于光束的余量为 (z−T)sinα−(r+H)cosα−w−g。z 从样品沿物镜轴量起，r 是外包络半径，T 是朝样品的最大行程，H 是最不利视场或扫描半径，w 是光束半径，g 是额外垂直安全余量。输入须覆盖玻璃、镜筒、压圈、偏心姿态和运动的最坏外形。对折线检查端点，对曲面搜索内部极小值并加密。角分离需另给实测或追迹得到的最大收集极角 `max_collection_deg`。未给则返回空。下面用一个假想轮廓点演示输入。
- `wilson` 输入 `passed` 和 `trials`，输出无量纲比例与双侧 95% Wilson 区间。假定独立同分布的二项试验，未含系统偏差。

```powershell
'{"wavelength_nm":560,"object_na":0.4,"field_diameter_mm":1,"wd_mm":4,"efl_mm":20,"tube_mm":200}' |
  & $py -I -B -S $run mcp preflight
'{"profile":[{"z_mm":3,"r_mm":4}],"angle_deg":61,"divergence_deg":1,"travel_mm":0,"scan_radius_mm":0,"beam_radius_mm":0.1,"reserve_mm":0.1}' |
  & $py -I -B -S $run mcp darkfield_clearance
```

## 四个项目工具

1. `integrity` 按项目根目录 monitor.lock.json 的 files 映射逐个核对 SHA-256。仅说明相对本地清单的内容一致性，不鉴别作者。其余工具在 evidence 中返回本次所用证据。changed 说明有变化，unverified 表示没有锁定或只覆盖一部分。结论必须带上此状态。
2. `review_duv` 仅兼容下文所述的旧版固定导出格式（legacy）。新工程可分别使用几何、证据和原生复测工具。
3. `sensitivity` 从 CSV 读取 parameter、unit、half_range 和 max_nm_plus、max_nm_minus、comp_max_nm_plus、comp_max_nm_minus，按给定误差端点的最坏 RMS 分别排序。须先核对半宽、单位和实际补偿器。排名描述给定预算的影响，不能直接解释为微分灵敏度。
4. `paired_trials` 每个情景用 label、csv、column 指明唯一标签、相对文件和布尔列。以 `id_column` 配对，默认 id，布尔取 true、false、1、0。检查重复或缺失 ID、预期总数、不一致的联合标志。输出各自通过数、相对第一组的增加或减少、全部情景的交集。同 ID 仍需核实原始抽样、预算和补偿条件相同。比较互斥控制策略时只解释各自结果与变化。评估多个温度均达标才用交集。不能以几个边际比例相乘代替联合统计。

工程目录由本机操作者选定，可在环境变量 `RAYLOOM_PROJECT` 中提供。branch 为工程内相对目录，根目录用点号。以下示意命令假定用户提供了对应清单、两项误差预算和十件配对试验表。请按实际列名和试验规模替换。程序不生成这些表。

```powershell
if (-not $env:RAYLOOM_PROJECT) { throw '请设置 RAYLOOM_PROJECT' }
$project = (Resolve-Path -LiteralPath $env:RAYLOOM_PROJECT).Path
& $py -I -B -S $run --project $project list
'{}' | & $py -I -B -S $run --project $project mcp integrity
'{"branch":".","table":"terms.csv","expected_terms":2,"rms_limit_nm":20,"top":2}' |
  & $py -I -B -S $run --project $project mcp sensitivity
'{"branch":".","expected_trials":10,"scenarios":[{"label":"fixed","csv":"trials.csv","column":"before"},{"label":"adjusted","csv":"trials.csv","column":"after"}]}' |
  & $py -I -B -S $run --project $project mcp paired_trials
```

## 旧版反向导出适配器（legacy）

`review_duv` 限定反向单色 266 nm、空气与熔石英交替、九个固定归一化视场、球面及偶次非球面、首面之前为光阑的特定导出结构。必须显式指定 `branch`、`na_min`、`field_diameter_mm`、`wd_min_mm` 和 `rms_limit_nm`。不支持任意 ZMX、环形遮拦或折反系统。

读取选中分支内的 design.json、reverse.zmx、reverse.zos、fields.csv、geometry.csv 和 native 下的 rays.csv、wavefront.csv、convergence.csv。若 reverse.zmx 不存在，保留原接口的 DUV266_reverse 文件名前缀作为兼容回退。精确列名、文件约定和离散采样见 [review.py](../scripts/review.py)。发布包不含这些工程文件。

程序核对部分 ZMX 文本关键项，逐场检查 1+12×72 的光线网格与参考点，另用几何追迹 6×24 复核 NA 和主光线。差异提示阈值分别为 10⁻⁵ 和 10⁻⁷ mm，仅作数值排错。读取三个场的归档衍射结果。RWCE20、RWRE80 与 RWCH12 独立触发复查。ZOS 与 ZMX 的字节比较只能确认内容是否相同。不同格式须用原生接口核对模型和结果。适配器没有启动原生仿真，不能据此宣称整机达标。
