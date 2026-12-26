# 用独立 OpticStudio 实例复测

仅在需要原生复测时运行 [zos_probe.py](../scripts/zos_probe.py)。它会占用独立许可证会话，MCP 默认不启用。使用已信任的、自包含的本地 .zmx 或 .zos 和可信的安装目录。只复制镜头主文件，镜头调用的自定义 DLL、外部数据文件、特殊材料目录或工程目录依赖都需另外核对。不要用它打开来源未知的模型。

## 在 Windows PowerShell 中调用

在当前 Python 环境配置好 pythonnet 和相应 .NET 运行时，切换到知光技能目录。MCP 启动隔离的主进程，原生子进程单独使用 `-E -B`。请预先将环境变量 `ZOS_ROOT` 设为本机可信的 OpticStudio 安装目录，`RAYLOOM_MODEL` 设为待测镜头的完整文件路径。

```powershell
$skill = (Get-Location).Path
if (-not $env:ZOS_ROOT -or -not $env:RAYLOOM_MODEL) { throw '请设置 ZOS_ROOT 和 RAYLOOM_MODEL' }
$model = (Resolve-Path -LiteralPath $env:RAYLOOM_MODEL).Path
$raw = '{}' | & python -I -B -S (Join-Path $skill 'scripts\rayloom.py') --native-model $model mcp zos_recheck
$code = $LASTEXITCODE
if ($code -ne 0) { throw '原生复测调用失败，请检查错误流' }
$report = $raw | ConvertFrom-Json
$report | ConvertTo-Json -Depth 8
```

通过 MCP 调用时使用 `ZOS_ROOT`，单独执行 `zos_probe.py` 时可用 `--install-dir` 覆盖。应能找到 ZOSAPI_NetHelper、ZOSAPI_Interfaces 和 ZOSAPI 三个 DLL。脚本仅在临时目录生成镜头副本，以 CreateNewApplication 启动，不附着于已打开的用户会话，不调用保存。应用退出后校验源文件散列。OpticStudio 自身可能写入它的常规缓存与许可日志。

## 读结果

- MCP 结果内 `native_exit_code=0` 与 `measured` 说明取到了数据。2 与 `partial` 说明仅完成部分检查，详见 `skipped`。调用失败时部分读数不能用于验收。原生库在 JSON 之外可能还输出运行诊断，MCP 在单独进程中隔离并计数。要排查诊断，可单独运行 `& python -E -B (Join-Path $skill 'scripts\zos_probe.py') --model $model`。保留 `source`、`sha256`、`source_unchanged` 和 `application` 以便复现，并与目标版本关联。不将未经清理的本机路径写入对外报告。
- `initial_system`、`nsc_editor` 仅检查能否读取顺序编辑器和新建非顺序编辑器。STAR 仅记录模块启用标志。三者均不能证明完成非顺序追迹、杂散光或 STOP 分析。
- 波前复测限定单配置、单波长、有限像面、无忽略视场且五项渐晕因子为零的常规顺序模型。按原文件的径向或矩形归一化读取各场 Hx、Hy。对于特殊光瞳、非标准视场映射、启用面型求解或非平面末面，另行核查实际物面和评价基准。
- `real_unpolarized` 在每个视场追迹中心和 12 个等间距半径，每环 72 个方位，共 865 条非偏振实光线，到原模型最后一面。若追迹失败、截光或坐标与方向出现非有限值，停止波前汇总。通过离散抽样仍需另查有效 NA、遮挡、真实物高和全行程机械净空。
- `fields` 给出每场数值，`max_nm` 分列原生 RWCE 20 环与 RWCH 12 环的最差值。操作数读数按第一个波长从波换算为 nm，不追加逐场调焦。对比存档时匹配视场坐标、波长、操作数、环数和像面，不从两列挑较低者。异常小值或两列分歧须结合光线、参考点及更密采样复核。
- 对反向建模的无限远校正物镜，最后一面对应样品，角视场对应平行空间，需要独立的主光线落点映射才能验收 物方视场。该复测本身不包含真实管镜、衍射、偏振、装调或热分析。
