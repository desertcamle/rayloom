# 旋转非球面的制造与检验复核

用 `scripts/surface.py` 中的 `audit_surface(radius_mm, semi_mm, conic=0.0, even_mm=None, samples=257)` 复核单面。先确认所在坐标系、有效半口径、面型和系数约定。仅读取旋转对称圆锥和未归一化的偶次多项式。

## 参数与口径

- `radius_mm` 为有符号顶点曲率半径。平面基底写 `null`，Python 写 `None`。不接受零半径。
- `semi_mm` 为分析半径 a，单位 mm。用光学有效半径审查完整通光区。若要分析光束足迹，另跑一次包络半径并清楚标识。机械留边、倒角和平边需单独建模。
- `conic` 为圆锥常数 k。`even_mm` 依次为 A4、A6 至最多 A34，缺阶用 0 补齐，Aₘ 的单位为 mm^(1−m)。Zemax Even Asphere 如有 A2 项须先核实，禁止直接移位。归一化多项式、Q 型、离轴面和自由曲面需另行转换并核对矢高与导数。
- `samples` 取 33 至 2049 间的奇数。输出基于两轮中更密的 2N−1 个点。各点取 r = a sin θ，θ 从 0 至 π/2 等分。

以下示例仅用于验证调用方式。请从本技能的 `scripts` 目录运行，示例面型不对应产品或工程处方。

```python
from surface import audit_surface
result = audit_surface(radius_mm=30, semi_mm=5, conic=-1, even_mm=[1e-6])
print(result["status"], result.get("bfs_rms_um"))
```

## 模型与输出

令 c = 1/R，平面基底取 c = 0。矢高以顶点为零，轴向正负号沿用处方。

```text
D(r) = 1 − (1+k) c² r²
z(r) = c r² / (1+√D) + Σ Aₘ rᵐ
p(r) = dz/dr = c r / √D + Σ m Aₘ r^(m−1)
```

`min_radicand` 给出全口径 D 的最小值。若小于 −2×10⁻¹⁵，`status=outside_real_domain`。在零附近 ±2×10⁻¹⁵ 内按 `vertical_edge` 处理。这两种情况都停止拟合，禁止通过截小有效口径放行。

最佳拟合球 BFS 与原面共轴，允许轴向平移 b。用复合辛普森积分对投影圆面积加权，最小化平均轴向残差平方。每个试探曲率 C 的 b 取 z−z球 的面积均值。对 |C|a ≤ 0.999999 取 33 个初始曲率，二分精化目标导数由负到正的区间，比较候选误差与端点值。纯球面、平面用解析值。数值搜索不能证明任意高阶面上的全局最优，`fit_at_bound` 表示结果受曲率搜索边界限制。遇到该状态或极陡面须复核拟合范围。

| 字段 | 判读 |
|---|---|
| `edge_sag_mm`, `min_sag_mm`, `max_sag_mm` | 边缘矢高及采样极值，单位 mm |
| `max_tangent_deg`, `max_tangent_at_mm` | 最大绝对切线角 max abs(atan p) 及对应径向位置。切线角相对垂直于光轴的平面 |
| `bfs_radius_mm`, `bfs_piston_mm` | 拟合球有符号半径和轴向平移，半径为 null 表示平面 |
| `bfs_pv_um`, `bfs_rms_um` | z−z球−b 的峰谷值及面积加权均方根，单位 μm |
| `max_slope_departure_um_per_mm` | max abs(p−p球) × 1000，单位 μm/mm |
| `max_normal_departure_mrad` | max abs(atan p−atan p球) × 1000，单位 mrad。陡面上须区分角差和斜率差 |
| `convergence.abs_delta` | 两轮拟合与采样所得各指标的绝对变化，单位同原指标。比较 `coarse_status` 和 `status` 确认拟合稳定 |

## 如何作工程判断

非球面可改变高阶像差校正能力。比较保留、换成球面或降低阶数的方案时，应在原 NA、视场、工作距离、机械净空和同一像面约束下重新追迹，区分直接替换损失与再优化结果。仅凭几何量不能推断像质收益。

PV 影响去除量评估，局部斜率和法向角差影响抛光可达性及检测动态范围。比较相同口径、材料与基准，再结合供应商的局部曲率、工具半径、干涉检测或补偿器、面形及中高频误差预算判断。PV 和 RMS 描述设计形状相对 BFS 的偏离，不代表实际面形误差。默认两轮采样的变化只是一项敏感性检查，不能当作误差上界。若接近决策阈值，增加采样并独立找局部极值。即使 `status=ok`，也只能说明几何计算完成。
