# 单端口 VNA 校准与独立验证

校准面选在接头或探针尖端。参考 [Keysight E5063A 单端口校准](https://helpfiles.keysight.com/csg/e5063a/measurement/calibration/basic_calibrations/1_port_calibration_reflection_test.htm)，用开路、短路和负载求出方向性、源匹配及反射跟踪误差。仪器已经在目标面完成校准时，直接使用已校准的测量结果。重复套用同一组系数会引入误差。

## 准备测量

1. 固定线缆、测量端口、参考阻抗、扫频点、输出功率和接收设置。逐件记录未校准的复反射 S1P。选择与实际接头、性别和校准件型号匹配的标准定义。延迟、开路边缘电容和短路电感可能使反射偏离理想 ±1。
2. [配置文件](../assets/osl/plan.json)的 standards 至少三组。每组 ideal 填该件在校准面处的已知 S1P，measured 填原始测量。可添加其他已知标准参与最小二乘拟合。另在 checks 提供未参与拟合的已知验证件及独立测量，至少一组。顶层 measured 填待测件原始记录。文件路径相对配置文件。所有文件必须采用相同频点和相同正实参考阻抗，不插值。
3. 先按测量计划确定独立件的复反射绝对误差门限 max_error 及待测件回损下限 min_rl_db。一次测量只能说明当前接头和当前设置。重新连接、线缆弯折或环境变化后应复测验证件。

## 运行与复核

在本技能目录运行。第二条命令使用第一条报告中的 exported 文件。每次测量选择独立输出名，校准失败时不会覆盖原有导出。

```sh
uv run scripts/osl.py assets/osl/plan.json --export corrected.s1p
uv run scripts/feed.py corrected.s1p assets/feed.s2p --error 0.01 --min-rl-db 10
```

对每个频点，令标准定义为 g、测量值为 m，方向性为 D、源匹配为 S、反射跟踪为 T。采用 [scikit-rf OnePort 所述三项模型](https://scikit-rf.readthedocs.io/en/latest/api/calibration/generated/skrf.calibration.calibration.OnePort.html)。

```text
m = D + T·g / (1 − S·g)
[g, 1, g·m] · [T − D·S, D, S]ᵀ = m
g = (m − D) / (T + S·(m − D))
```

逐频点用复数最小二乘解第二式，再按第三式还原独立件及待测件。max_fit_error 是拟合标准回代时的最大复数距离。恰好三件时回代误差可能接近零，仍需查看独立件 max_check_error。后者使用 |g还原−g定义|，能识别幅度相同但相位不符的情况。该值没有覆盖所有可能负载，不能直接当作后续去嵌的误差上界。应另外评估仪器、标准件模型及连接重复性。

- condition 是上述矩阵的二范数条件数。max_condition 默认 1e8，作为可调数值诊断阈值。若秩不足或条件数过高，检查标准件反射是否过于接近，改用分布更广的标准件。反演分母退化也会留下未确认频点。
- 独立验证失败返回 1，该频点不参与待测件判定。待测件回损低于要求也返回 1，但若所有频点校准有效，仍可导出校准数据。仅存在未确认频点返回 3，输入错误返回 2，全部通过返回 0。任何频点缺少有效校准时 exported 为空，已确认的超限优先保留。
- 示例在 2.40、2.45、2.50 GHz 使用非理想合成标准。原始读数的最差回损为 8.57 dB，校准面为 11.13 dB。再按[馈线去嵌](feed.md)移到天线馈点后为 5.77 dB，因此第二条命令按预期返回 1。此处 0.01 是独立假设的测量误差半径。这组结果无法说明天线辐射效率或真实性能。

## 重复接插验证件

[NIST 的重复 S 参数测量研究](https://www.nist.gov/publications/quantifying-variance-components-repeated-scattering-parameter-measurements-110-ghz) 分层研究重新校准、重新连接和重复读数产生的变化。本工具固定一套校准，逐频点描述同一验证件多次连接的差异。连续采集同一连接的多条曲线不能替代实际断开和重连。

在每个 checks 条目内，measured 是第一次连接，remates 列出随后重新连接取得的原始 S1P。每组共用一个 ideal。min_connections 计入第一次连接，默认 2。设置重复接插检查时须给出 max_span，使用复反射系数的绝对距离。不同验证件分组计算，不跨组配对。

```sh
uv run scripts/osl.py assets/osl/remate.json
```

对校准后的复反射 g₁…gₙ，先计算复数平均值 c。每个频点的 repeatability 记录以下量。

| 字段 | 计算与用途 |
| --- | --- |
| connections | 各次文件名、校正后的复反射和相对定义值的距离，每次都要满足 max_error |
| bias | c 到定义值的距离。固定偏移可能使此值很大，即使多次接插的读数很接近 |
| std | 各次到 c 的距离平方和除以 n−1 后开方。少于两次时留空 |
| span | 所有两两复数距离的最大值。它能揭示平均时相互抵消的相位变化 |

[重复接插示例](../assets/osl/remate.json) 在 2.45 GHz 保持反射幅度不变，将后两次相位分别偏移 ±0.012 rad。单次最大偏差约 0.003768，低于 0.005。两次相距约 0.007536，超过 0.006。worst_pair 定位到 verify_b.s1p 和 verify_c.s1p。若多组验证件使用不同的跨度限值，worst_pair 保留绝对跨度最大的记录，worst_margin_pair 按各自限值减去跨度，定位裕量最小的一组。板级示例按后者显示频点和文件名。该点的校准验证失败，整次运行返回 1 且不导出。只有连接次数不足时返回 3。已知超限优先保留。

板例 RF-18 是失败诊断示例，独立于 RF-17 的单次校准演示。项目要求重复接插时，将 RF-15 的 input_from 指向实际承担这项验证的校准检查，以便校准失败时阻止下游使用未验证的结果。跨度和标准差描述这批观测，不包含所有温漂、线缆扰动或系统误差，也不直接给出待测件的误差半径。

## 按参数生成标准件

[Keysight 校准件定义说明](https://helpfiles.keysight.com/csg/e5080a/s3_cals/standards_tab.htm) 区分偏移段单程延迟、特性阻抗、损耗、开路边缘电容和短路残余电感。优先用与手中实物对应的厂家数据。以下示例使用合成参数。

```sh
python3 scripts/standard.py assets/osl/example_open.json --export open-model.s1p
uv run scripts/osl.py assets/osl/offset.json --export corrected-offset.s1p
```

第一条按[开路示例](../assets/osl/example_open.json)中的 frequency_hz 和 z0_ohm 输出 S1P。第二条在[校准配置](../assets/osl/offset.json)的 standards 或 checks 中用 model 代替 ideal，自动使用实测网格和参考阻抗。不同件可混用两种定义，同一件只能选一种。内联模型不填 frequency_hz 和 z0_ohm。

| kind | 终端参数 | 解释 |
| --- | --- | --- |
| open | capacitance_ff | 并联边缘电容，单位 fF。理想开路填 [0] |
| short | inductance_ph | 串联残余电感，单位 pH。理想短路填 [0] |
| load | resistance_ohm | 正实电阻，单位 Ω |

电容和电感数组为从常数到三次项的 1 至 4 个系数。令 x = f / 10⁹ Hz，按 a₀ + a₁x + a₂x² + a₃x³ 求值。若原始公式以 Hz 为自变量、结果为 F 或 H，第 k 项分别乘 10^(15+9k) 或 10^(12+9k) 转成这里的系数。若来源另有显示倍率，先还原物理单位。min_hz 和 max_hz 可限制适用频段，超出范围或算出负电容、负电感返回 2。

偏移段使用实数 line_ohm，默认等于参考阻抗。delay_ps 是单程延迟。loss_db 是单程、恒定的幅度衰减分贝数，两者默认 0。它与厂家按趋肤效应定义的 GΩ/s 参数量纲不同，不能直接填入。若频变损耗显著，请用包含该效应的 S1P 定义。下式中 τ 单位为秒，Z 是偏移段阻抗，Z₀ 是测量参考阻抗。

```text
Γ端 = (Z负载 − Z) / (Z负载 + Z)
r = Γ端 × 10^(−loss_db / 10) × exp(−j4πfτ)
ρ = (Z − Z₀) / (Z + Z₀)
Γ面 = (r + ρ) / (1 + ρr)
```

[独立 ngspice 网表](../assets/standard.cir) 用 53 Ω 无损线、28 ps 单程延迟和 50 Ω 参考，在 1 至 10 GHz 各测 19 点。终端分别为 55 fF、40 pH 和 49.5 Ω。[测试](../test_standard_spice.py) 按端口电压验证复反射。RF-19 另用传输矩阵生成三件带 0.015 dB 单程损耗的合成记录，并用独立 S1P 验证件检查校准结果。这些算例不能证明特定实物校准件的准确度。
