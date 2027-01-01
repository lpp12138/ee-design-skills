# 用 VNA 反射数据定位阻抗变化

## 先确定时间零点

画出校准面、转接头、连接器、走线、过孔和远端负载，标注各段长度与传播速度。先选定低通扫频范围、点数和步进，再校准。保存包含相位的复数 S11 或 S22，并记录端口参考阻抗。双端口数据中另一端按其参考阻抗匹配。若校准面在电缆末端，连接器和测试夹具也会产生反射。需要把零点移到板端时，先[去除夹具](deembed.md)，避免再扣一次夹具延时。

## 频域数据如何变成阶跃

1. **检查低频覆盖。** [scikit-rf 的阶跃响应说明](https://scikit-rf.readthedocs.io/en/latest/skrf/generated/skrf.network.Network.step_response.html) 要求均匀频率间隔并补至直流。优先采集 Δf、2Δf、…、NΔf。直流反射系数应为实数，已知直流端口等效电阻时可用 `Γ(0) = (Rdc − Z0) / (Rdc + Z0)`。直流值填零意味着假设直流匹配。没有直流证据时记录外推假设，改变假设复算，检查平台和基线是否敏感。仅有带通频段或隔直器件缺少低频模型时，可用带通冲激定位反射，避免据此给出绝对阻抗。
2. **检查窗函数。** 对复数反射谱加窗，利用共轭对称补出负频率，逆变换得到冲激响应，沿时间积分得到阶跃反射系数 ρ。窗函数应保留直流增益。减弱高频截断引起的旁瓣通常会展宽边沿。保持参考面与频段不变，比较不同窗下的位置、幅值和振铃。
3. **换算表观阻抗。** 对实数正参考阻抗使用 `Zapp = Z0 × (1 + ρ) / (1 − ρ)`。例如 50 Ω 系统中 ρ = 0.2 对应 75 Ω。ρ 接近 1 时换算对微小误差极敏感。强反射后的多次往返、损耗、色散及邻近反射重叠都会改变后续平台，需结合叠层、结构位置和反向测量复核。

## 区分距离、范围和分辨率

- **位置。** 反射时间包含往返，均匀线段距参考面的单程距离为 `d = vp × t / 2`。例如速度因子 0.60、回波延迟 1 ns，对应约 90 mm。多种介质串接时按各段往返延时相加。用已知长度的直通试片标定传播速度，保留速度估计误差。
- **范围。** 频率步进 Δf 决定时域重复周期 `1 / Δf`。若显示窗以零为中心，正时间只占半个周期。减小频率步进后重测，随周期移动的结构可能是混叠。远端衰减还会进一步限制可见范围。
- **分辨率。** 有效带宽与窗函数共同决定 10%–90% 阶跃上升时间 tr。相近幅度的两个反射需要约 `vp × tr / 2` 的间距才能区分。频谱补零只加密显示采样。对图上相邻的异常点，先查[Keysight 时域分辨率与混叠说明](https://helpfiles.keysight.com/csg/e5080a/time/timedomain.htm)，再决定扩大带宽还是缩小步进。

复测时参照 [scikit-rf 微带线测量与仿真案例](https://scikit-rf.readthedocs.io/en/latest/examples/networktheory/Time%20domain%20reflectometry%2C%20measurement%20vs%20simulation.html)，在同一参考面、相同频段和窗口下对照直通线与待测线。记录异常位置区间、幅值、对应板上结构以及改变窗口或端口后是否仍能复现。

## 复跑合成阶梯线

从 ee-rf 目录运行。示例故意设置一个 75 Ω 区段，预期退出码为 1。

```sh
uv run scripts/tdr.py assets/step.s1p --start-ns 0 --stop-ns 4 \
  --vf 0.6 --target-ohm 50 --tolerance-ohm 5 --csv trace.csv --svg trace.svg
```

![合成阶梯线的表观阻抗、往返时间与估计单程距离](../assets/step.svg)

[输入数据](../assets/step.s1p) 为无损 50 Ω–75 Ω–50 Ω 结构。到第一个界面和通过中段的往返延时各为 1 ns。设 d = exp(−j2πf × 1 ns)，界面反射系数 r = 0.2，合成 S11 为 d × r × (1 − d) / (1 − r²d)。从直流到 12.8 GHz 每隔 100 MHz 取一点。实际段落的理论起止距离在给定速度假设下约为 90 和 180 mm。

- Hamming 窗下，计算得到约 75.08 Ω 的峰值。按 55 Ω 上限检测到的连续异常区间约为 0.976–2.029 ns，对应 87.8–182.5 mm。峰值位置约为 98 mm。定位界面时还要看边沿和平台，阈值交点随带宽和判据变化。
- --port 从 1 开始，默认读取 S11。默认目标为该端口的参考阻抗。--window 可选 hamming、hann、rect，rect 表示不加权。只取非负时间，--stop-ns 必须小于重复周期的一半，窗内至少有两个采样点。仅当给定 --vf 才输出距离。
- CSV 记录时间、反射系数、表观阻抗和估计距离。excursions 按方向分组连续越限点，在相邻点之间按反射系数线性插值求阈值交点。start_clipped 或 stop_clipped 为真表示相应边界仅是观测范围，完整异常区间未知。若窗内 |ρ| ≥ 1，需复核直流值、强反射和振铃，工具不输出有限正阻抗结果。
- 返回 0 表示窗内采样满足容差或未指定容差（unrated），1 表示至少一个采样超限，2 表示输入或计算错误，3 表示存在已标记的插值点或直流假设影响验收结论。项目计划可使用工具名 tdr 读取 maximum.ohm、minimum.ohm、worst.ns、max_deviation_ohm 等字段。仅在确有异常时才存在相应的 excursions 列表项。

## 复跑公开实测阶梯微带线

从 [scikit-rf 的 measurement 目录](https://github.com/scikit-rf/scikit-rf/tree/master/doc/source/examples/networktheory/tdr_measurement_vs_simulation/measurement) 选择 P1-MSL_Stepped_140-P2.s2p。原始数据从 1 MHz 开始，频率步进 1 MHz，最高 10 GHz。按原教程选择直流外推、Hamming 窗和零补点数 0。第三方数据未放入仓库。

```sh
uv run scripts/tdr.py P1-MSL_Stepped_140-P2.s2p --port 1 --extrapolate \
  --start-ns 0 --stop-ns 2 --csv measured.csv --svg measured.svg
```

--extrapolate 调用 scikit-rf 的 extrapolate_to_dc(kind="linear")。若有已知直流值则改用 --dc-gamma 加实数值。仅允许在缺少一个直流点时使用其中一项。原样例外推 Γ(0) 约 0.00212。所选时间窗包含 41 个点，最低约 24.74 Ω（0.80 ns），最高约 65.90 Ω（1.05 ns）。逐点与原教程相同处理流程比对，时间与阻抗一致。这是对软件处理流程的复核，不能直接把表观阻抗极值当作各段的截面阻抗。


## 去嵌前后从两端复核参考面

在仓库根目录运行[双向 TDR 计划](../../ee-sim-verify/assets/tdr-fixture.json)。它用[合成通道](../../ee-pcb-layout/assets/channel.s2p)作为含夹具的网络，端口 1 的 180 ps 匹配线中有 100 ps 被定义为[夹具](../assets/fixture-100ps.s2p)。两端分别检查去嵌前后的反射，使用相同的 125 MHz 步进、20 GHz 带宽、Hamming 窗和 0–1 ns 时间门。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/tdr-fixture.json --jobs 2 --out reports/tdr-fixture
```

| 观测端口 | 去嵌前最低阻抗位置 | 去嵌后最低阻抗位置 |
| --- | ---: | ---: |
| 1 | 0.39875 ns | 0.19938 ns |
| 2 | 0.32399 ns | 0.32399 ns |

端口 1 到不连续处的往返时间减少约 200 ps，剩余偏差小于一个时域采样间隔。端口 2 看到的远端仍是匹配负载。四条曲线都不满足演示容差 50 ±5 Ω，整份计划预期退出 1。这个位置是窗内最低阻抗的采样时刻，不能直接当成几何界面。实际夹具的反射和损耗可能改变波形。

**频点证据。** 每个时域采样都依赖整个频谱。输入含本仓库[插值标记](group_delay.md#级联和去嵌数据的来源)时，报告给出 interpolated_hz 和 interpolated_spectrum，阻抗字段为空，不生成或覆盖 CSV、SVG。复跑前留意旧输出。第三方文件没有标记时仍需查采集记录。项目 sweep 检查原文件频点，指定或外推的直流值不会满足 required_hz 中的 0 Hz 要求。

## 缺少直流点时检查验收结论是否稳定

当输入从一个频率步进开始，且有依据将实数直流反射系数限定在一个区间内时，可以用 `--dc-range LOW HIGH`。两端必须在 −1 至 1 内，且下限小于上限。不能与文件内 DC、--dc-gamma 或 --extrapolate 共用。直流区间应来自独立的端口电阻测量或电路模型，范围不明时保留为待测项。

在 ee-rf 目录运行[合成交流匹配样例](../assets/dc-gap.s1p)。时间门为 0–4 ns，目标为 50 ±5 Ω。

```sh
uv run scripts/tdr.py assets/dc-gap.s1p --start-ns 0 --stop-ns 4 \
  --dc-range -0.1 0.1 --tolerance-ohm 5 --csv dc.csv --svg dc.svg
```

区间中点给出平坦的 50 Ω。考虑全部输入区间后，阻抗包络约为 41.81–59.80 Ω。只有约 −0.05898 至 +0.05337 的直流反射系数能使整个时间门通过，因此返回 3，需补测直流。此区间仅是符合示例容差的数学解，不可据此反推真实直流值。

固定其余频点和窗函数后，逆变换与积分对直流分量是线性的。工具分别计算两个端点并检查中点。对于每个时刻，把阻抗容差换算成反射系数上下限，在两个端点之间求满足条件的直流范围，再取所有时刻的交集。同一条曲线必须共用一个直流值。即使每个采样点都能单独落在容差内，各自允许的直流范围也可能没有交集。

- 交集覆盖完整输入区间时返回 0，无交集返回 1，仅部分满足返回 3。没有容差时保留未评级状态。若端点导致时间门内反射超出开区间 (−1,1)，返回 2，停止换算。
- JSON 的 minimum、maximum、worst、margin_ohm 和 excursions 描述中点曲线。sampled_status 反映整体判断。dc_sensitivity 中的 passing_gamma 是全窗可行区间，空值表示无解。worst_margin_ohm 按包络最差点计算，负值也可能意味着需要复测。
- CSV 附加 dc_min_ohm 和 dc_max_ohm。SVG 实线表示中点，蓝色阴影表示包络。此分析不覆盖交流测量误差、夹具误差和带宽截断偏差。

## 分段估算反射位置

若参考面到异常处经过不同介质或不同层，按所选端口的传播顺序填写[路径表](../assets/tdr-path.csv)。segment 是不重复的段名，length_mm 是沿走线量得的长度，vf_min 和 vf_max 是该段速度因子上下界，满足 0 < 下界 ≤ 上界 ≤ 1。反向观察时保留原表，使用 --reverse-path 并核对参考面。均匀线也可以沿用 --vf。两种模式互斥。

```sh
uv run scripts/tdr.py assets/step.s1p --start-ns 0 --stop-ns 4 \
  --path-csv assets/tdr-path.csv --zero-error-ps 20 --tolerance-ohm 5 --csv path.csv
```

--zero-error-ps 是往返时间零点的最大绝对误差，单位 ps，默认按零处理。对每段计算往返时间 Δt(ns) = length_mm / (149.896229 × vf)，累加得到各段末端的到达时间。分别用全部下界和全部上界建立最慢、最快两条路径。在最慢路径上查 t − δt 的距离，在最快路径上查 t + δt 的距离。标称距离用每段速度因子的中点计算。

合成例子的超限起点约在 0.976 ns，可能位置为 83.10–92.38 mm，跨越 launch 和 inner 的边界。最大偏差约在 1.089 ns，范围为 92.78–102.27 mm，仅对应 inner。两者分别描述阈值交点和最差采样点。示例路径用于演示定位，不能凭这两个时刻认定物理缺陷。

- JSON 的 worst.location、minimum.location、maximum.location 及各超限区间的 start_location 和 stop_location 给出范围与候选段。boundary 表示涉及多个段。gate_clipped 表示时间门截断，该位置只代表门边采样点。
- 若范围越过参考面或路径终点，越界的一侧返回空值，flags 标明 before_reference 或 past_end。CSV 的 distance_min_mm 和 distance_max_mm 采用相同规则。分段路径的 SVG 仅画时间轴。
- 位置估算不改变阻抗判定。若同时提供 --dc-range，位置基于直流中点曲线。估计范围只覆盖给定速度和时间零点误差，不含带宽、色散、窗函数和采样造成的偏移。跨版报告会比较路径内容，路径变化时停止计算改善量。

### 从两端定位同一处不连续

固定路径表起点和走线方向。例如从连接器 A 到 B 建表，测 A 端时使用 --port 1，测 B 端时使用 --port 2 --reverse-path。实际端口号按测试接线填写。--reverse-path 只改变路径的遍历顺序，不切换 S 参数。使用两份独立 S1P 时两次均为 --port 1。两端都要校准到表中端点。

- mm、min_mm、max_mm 仍从当前测量端算起。path_mm、path_min_mm、path_max_mm 始终从 CSV 第一段的起点算起，CSV 中也附加这三列。若总长为 L，反向测得距离范围 [a,b]，则对应路径坐标 [L−b,L−a]。超出路径时只保留有依据的边界。
- 先对齐反射特征。阻抗异常占据一段长度时，正向进入该段的边沿通常对应反向离开该段的边沿。不要默认两侧最大偏差点就是同一个结构。若区间不重合，检查参考面、路径方向、色散和时间分辨率。
- 在 ee-rf 目录执行 `python3 -m unittest test_tdr.TdrTests.test_same_reflector_seen_from_both_ports`。测试构造两侧速度因子为 0.55 和 0.70 的双端口，比较同一个正反射阶跃的半高交点。该验证覆盖理想反射与坐标换算，不代表实际仪器的位置精度。
