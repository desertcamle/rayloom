# Rayloom 知光

> 独立个人教学项目，版本 1.0.0。产品名称仅用于说明兼容性。本项目与同名服务、Ansys、OpenAI 及所列参考项目没有隶属、赞助或认证关系。仓库只包含通用工具和虚构算例。使用原生复测时，请自行取得相应软件及 API 的合法授权。

**给光学设计做一次可复算的检查。** Rayloom 把常用的光学计算、光机净空检查和公差表复核做成了命令行工具，也能作为 Codex 技能或本地 MCP 服务器使用。

*Rayloom is a local optical engineering toolkit for Codex, the command line, and MCP clients. Check first-order estimates, trace refractive rays, inspect surface geometry, and compare paired tolerance trials. An optional ZOS-API probe rechecks a trusted OpticStudio model.*

[快速上手](#快速上手) · [在 Codex 中使用](#在-codex-中使用) · [工具清单](#工具清单) · [本地 MCP](#本地-mcp) · [工程复核指南](references/engineering.md)

## 快速上手

核心工具只依赖 **Python 3.8+ 标准库**。下载并解压仓库后，在仓库根目录运行以下命令。若解释器命令为 `python3`，请相应替换 `python`。

```sh
python -I -B -S scripts/selftest.py
python -I -B -S scripts/rayloom.py list
python -I -B -S scripts/rayloom.py call preflight --input examples/preflight.json
```

[示例输入](examples/preflight.json)是假设的 550 nm 无限远校正系统。物镜焦距 20 mm，物方 NA 为 0.25，管镜焦距 200 mm，物方视场直径 1.2 mm。输出的关键量可以手算核对。

|输出字段|预期值|计算依据|
|---|---:|---|
|`ideal_abs_magnification`|10|200 ÷ 20|
|`ideal_image_diameter_mm`|12 mm|1.2 × 10|
|`air_sine_pupil_estimate_mm`|10 mm|2 × 20 × 0.25|

这些是一阶估算。真实通光口径还取决于瞳的位置、离轴光束偏移和机械遮挡。基础自检不会启动 OpticStudio。

## 在 Codex 中使用

1. 下载仓库，把含有 [SKILL.md](SKILL.md) 的目录命名为 `rayloom`。保留 `scripts/`、`references/`、`agents/` 和 `examples/` 目录结构。
2. 仅对当前仓库启用时，将目录放在仓库根下的 `.agents/skills/rayloom/`。对当前用户启用时，放在 `$HOME/.agents/skills/rayloom/`。选一个位置即可。
3. 在 Codex 中输入 `$rayloom` 选择技能。若技能未出现，确认 `SKILL.md` 所在层级，再重启 Codex。参见 [Codex 技能文档](https://developers.openai.com/codex/skills/)。

可以从这个问题开始。

> $rayloom 请用 examples/clearance.json 检查斜照净空，指出最先挡光的位置和余量。保留原输入，说明还需要哪些轮廓点才能判断整套镜筒是否通光。

技能提供复核流程和调用说明。也可以直接运行下列命令，无需注册常驻服务。

## 三个可复算的小实验

```sh
python -I -B -S scripts/rayloom.py call trace_bundle --input examples/plane.json
python -I -B -S scripts/rayloom.py mcp darkfield_clearance --input examples/clearance.json
python -I -B -S scripts/rayloom.py --project examples mcp paired_trials --input examples/paired.json
```

|示例|预期结果|如何解读|
|---|---|---|
|[空气平面传播](examples/plane.json)|10° 主光线落在 Y ≈ 0.176327 mm|传播 1 mm 后的横向位移等于 tan(10°) × 1 mm。可用于检查角度、符号和坐标。|
|[斜照与镜座](examples/clearance.json)|`clears_profile=false`，最小余量约 −0.2845 mm|给定轮廓的第二个点挡光。这个例子特意保留了干涉，命令成功执行时仍会报告负余量。|
|[按编号配对](examples/paired.json) · [数据](examples/trials.csv)|A 通过 4/6，B 通过 5/6，两条件都通过 3/6|六行数据为虚构样本。示例没有校验清单，因此 `evidence.state` 为 `unverified`。|

## 工具清单

启动参数决定可用工具。用 `list` 查看当前接口和输入 JSON Schema。长度通常用毫米，波长用纳米，角度用度。字段名和各工具文档给出具体约定。

|启用方式|工具|用途与限制|
|---|---|---|
|默认|`preflight`|按物方 NA、视场全直径和顶点工作距离估算倍率、瞳径及截止频率。|
|默认|[`trace_bundle`](references/trace.md)|对前置圆形光阑、同轴折射面和固定接收平面做几何追迹。检查失败光线、截光和实际边缘 NA。|
|默认|[`audit_surface`](references/surface.md)|计算旋转对称球面及偶次非球面的矢高、斜率和相对最佳拟合球的偏离。|
|默认|`darkfield_clearance`|检查给定轮廓点的外部斜照余量。连续曲面的内部极小值需补点。|
|默认|`wilson`|为独立二项试验的通过比例计算双侧 95% Wilson 区间。|
|`--project`|`integrity`|核对 `monitor.lock.json` 所列文件的 SHA-256。只检查相对于本地清单的内容一致性。|
|`--project`|`sensitivity`|按正负公差端点的最差 RMS 波前误差排序，比较补偿前后变化。|
|`--project`|`paired_trials`|按样本 ID 核对多个条件的通过数、得失与交集。读取已有 CSV。|
|`--project`|`review_duv`|适配特定九场反向单色熔石英归档格式。使用前请核对[目录和字段约定](references/run.md)。|
|`--native-model`|[`zos_recheck`](references/zos.md)|用独立 OpticStudio 实例读取预先指定的可信模型副本，按支持范围复测。|

## 本地 MCP

- `call` 在当前进程执行计算。
- `mcp` 启动一次本地 stdio 子进程，完成初始化、工具发现和调用后退出。
- `serve` 启动由 MCP 客户端管理的 stdio 服务，使用逐行 JSON-RPC。默认只开放五个计算工具。

已安装 Codex CLI 时，可在仓库根目录用 PowerShell 注册本地服务。以下命令会修改 Codex 的 MCP 配置，按需执行。

```powershell
$entry = (Resolve-Path -LiteralPath 'scripts/rayloom.py').Path
$interpreter = (Get-Command python -CommandType Application | Select-Object -First 1).Source
codex mcp add rayloom -- $interpreter -I -B -S $entry serve
codex mcp list
```

其他 MCP 客户端可将同一解释器设为启动命令，把 `-I`、`-B`、`-S`、脚本绝对路径和 `serve` 依次设为独立参数。详见 [Codex MCP 文档](https://developers.openai.com/codex/mcp/)与[参数参考](references/run.md)。

如需读取归档，在子命令前加入 `--project` 和一个专用证据目录。输入表名使用该目录下的相对路径。只绑定需要审阅的文件，避免把整个用户目录开放给客户端。`--input` 放在工具名后，也可从标准输入传入 JSON。

## 可选的 OpticStudio 复测

需要 Windows、已安装的 OpticStudio、可用的 ZOS-API 许可，以及与本机 .NET 运行时兼容的 Python 和 `pythonnet`。按[原生复测说明](references/zos.md)配置 `ZOS_ROOT`。仅在可信、自包含的 `.zmx` 或 `.zos` 文件上运行。

```powershell
$model = Read-Host '请输入可信镜头文件的绝对路径'
'{}' | python -I -B -S scripts/rayloom.py --native-model $model mcp zos_recheck
```

复测会占用许可会话，仅复制镜头主文件。外部 DLL、玻璃库和数据依赖需单独检查。看到 `partial` 时，请查看 `skipped`，确认哪些量实际取得。复测入口不保存优化处方。基础几何追迹不支持折返反射、中心遮挡、偏振或衍射。几何净空不能给出暗场背景功率，抽样通过比例也不能直接当成实测量产良率。

## 来源与使用范围

工程思路及参考链接见[工程复核指南](references/engineering.md#参考思路)。本仓库不分发厂商程序、玻璃目录、专利处方或实机数据。算例用于复算和教学，不能据此判断特定产品的制造、专利实施或市场准入条件。第三方名称和商标归相应权利人所有。

当前版本未附加开源许可证。公开可见并不代表授予任意改编、再分发或商用权利。使用时请遵循适用法律及 [GitHub 服务条款](https://docs.github.com/en/site-policy/github-terms/github-terms-of-service)。

## 贡献

欢迎提交可复现的数值反例、边界测试和文档修正。请附最小化的虚构输入、Python 版本、运行命令、预期值和实际结果。涉及单位、坐标或采样约定的改动请同步更新示例和自检。提交前请移除真实处方、客户数据、本机路径、许可信息及未脱敏日志。
