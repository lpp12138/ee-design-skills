# 光电二极管跨阻放大器的反馈补偿与噪声

先按光电流方向检查输出摆幅。若正电流定义为流入反相求和节点，低频输出约为 Vref − I × Rf。把环境光、信号峰值、暗电流和输入偏置电流按方向计入，给运放输出和后级 ADC 都留出余量。即使后级会扣除背景，也要检查第一级在强光下是否饱和。

## 按电容的两个端点归类

对照 [TI SSZTBC4 的输入与反馈寄生分析](https://www.ti.com/document-viewer/lit/html/SSZTBC4) 和 [ADI 光电传感器设计的 AC Considerations、图 5–6](https://www.analog.com/en/resources/technical-articles/optimizing-precision-photodiode-sensor-circuit-design.html)，在原理图和 PCB 上分别标出以下两组电容。

- **输入电容 Ci** 包括实际偏压下的二极管结电容、运放反相端共模电容、差模电容及求和节点对交流地的寄生。这里假设同相端和二极管偏置端在关注频带内为低阻抗。数据手册若已给出总输入电容，先核对是否包含差模项。
- **反馈电容 Cf** 包括外接补偿电容、反馈电阻自身跨端电容及输出到求和节点的耦合。未装补偿电容时仍保留寄生。缩短求和节点和反馈路径，避免输出走线与输入长距离平行。可编程增益电路还要检查关断开关形成的旁路，见 [ADI 图 11–13](https://www.analog.com/en/resources/analog-dialogue/articles/programmable-gain-transimpedance-amplifiers.html)。

## 从噪声增益看补偿取舍

沿用 [TI SBOA055A 式 1、2](https://www.ti.com/lit/an/sboa055a/sboa055a.pdf#page=1) 的并联反馈模型，忽略二极管并联电阻的影响。令 s = j2πf，A 为运放开环增益。

```text
Zf = Rf / (1 + s Rf Cf)
NG = 1 + s Ci Zf = [1 + s Rf (Ci + Cf)] / (1 + s Rf Cf)
T  = A / NG
Zt = Vout / Iin = −Zf × T / (1 + T)
```

噪声增益 NG 无量纲，跨阻 Zt 的单位为 Ω。NG 从 1 开始，在 1/[2πRf(Ci+Cf)] 附近上升。Cf 大于零时，它在 1/(2πRfCf) 附近转向高频平台 1 + Ci/Cf。增大 Cf 往往能改善交越附近的相位裕量，也会压低信号带宽。用 |T| = 1 检查环路交越，用 |Zt| 相对低频值的下降检查信号带宽，并单列通带峰化。若二极管并联电阻 Rd 不可忽略，改用 NG = 1 + Zf(1/Rd + sCi)，并计入 Rd 的热噪声。

## 区分光电流散粒噪声和电路底噪

按 [ADI ADPD2210 第 10 页 Shot Noise](https://www.analog.com/media/en/technical-documentation/data-sheets/ADPD2210.pdf#page=10)，普通光电二极管在独立载流子近似下，单边散粒噪声电流功率谱密度为 2qI，单位 A²/Hz。I 取工作点平均电流。分别给出光生电流和反偏暗电流时，按独立来源相加，已包含暗电流的总读数只用一次。扣除直流背景仍会留下环境光散粒噪声。

按 [ADI 的 Calculating TIA Noise、图 7–8](https://www.analog.com/en/resources/analog-dialogue/articles/programmable-gain-transimpedance-amplifiers.html)，把散粒噪声、运放输入电流噪声和反馈电阻等效电流噪声 4kBΘ/Rf（Θ 为绝对温度，kB 为玻尔兹曼常数）的功率谱分别乘以 |Zt|²。运放输入电压噪声的功率谱乘以 |NG × T/(1+T)|²。对独立项求和，在相同测量频带积分后开方。即使信号跨阻已开始衰减，电压噪声仍可能被高频噪声增益放大。

## 实板复核

1. 固定反偏、温度和采集带宽，遮光测直流偏移与输出噪声。再逐档增加稳定背景光，在未饱和区比较噪声方差随平均光电流的变化。光源自身强度波动和偏置纹波也会贡献噪声。
2. 用已校准的小信号调制光源扫频，或经已知复阻抗注入交流电流，记录跨阻、峰化和带宽。把注入器件的附加导纳计入模型，避免直接用普通探头加载求和节点。
3. 在相同光强和负载下只换反馈电容，比较阶跃振铃和进入误差带的时间。另测强光过载后的恢复。若小信号结果偏离模型，先复核实际偏压下的结电容、反馈寄生和运放开环响应。

## 用脚本选反馈电容

在仓库根目录运行，计算只需 Python 标准库，交叉验证还需 ngspice。

```sh
python3 ee-analog-precision/scripts/tia.py ee-analog-precision/assets/tia.json
python3 -m unittest discover -s ee-analog-precision -p test_tia.py
```

[示例配置](../assets/tia.json) 的反馈电阻为 100 kΩ。外接电容的公差为 ±5%，反馈寄生为 0.15 至 0.35 pF。运放与布线合计输入电容 5 pF，二极管在不同工况下取 10、25、40 pF。用合成参数演示以下筛选过程。

1. 将实际外接值填入 `installed_pf`，未安装填 0。将可采购值填入 `candidates_pf`。每个标称值分别计算外接电容与反馈寄生同时取下界、同时取上界时的总反馈电容。每个端点遍历 `diode_pf` 的全部样点。中间工况需要另外加密，不能据此保证整个连续区间。
2. 在 `input_pf` 中只填二极管之外的输入电容。`dc_gain` 用线性倍数，`gbw_hz` 是单主极点增益带宽积。输入噪声密度分别用 nV/√Hz 和 pA/√Hz。`photo_ua` 为平均光生电流，包含环境光，`dark_na` 单独填暗电流。
3. 读取 `installed.worst`。每个指标的 `case_index` 指向同一反馈电容配置下从 0 编号的 `cases` 数组，负裕量代表超限。`recommended` 在通过全部样点的标称值中选择最小带宽最高的一项，无解时返回 null。已装值合格返回 0，超限返回 1，输入错误返回 2，启动后续拍证据不足返回 3。

| 外接值 | 最小相位裕量 | 最大跨阻峰值 | 最小带宽 | 最大输出噪声 |
| ---: | ---: | ---: | ---: | ---: |
| 0.5 pF | 20.96° | 8.787 dB | 1236.6 kHz | 69.51 µV RMS |
| 1.8 pF | 52.21° | 1.223 dB | 886.7 kHz | 63.43 µV RMS |
| 2.2 pF | 59.39° | 0.365 dB | 705.9 kHz | 61.25 µV RMS |
| 2.7 pF | 66.50° | 0 dB | 561.8 kHz | 58.61 µV RMS |
| 示例要求 | ≥55° | ≤1 dB | ≥600 kHz | ≤70 µV RMS |

![40 pF 结电容和反馈电容下界时的归一化跨阻响应](../assets/tia.svg)

图中固定结电容 40 pF，外接值取 −5%，反馈寄生 0.15 pF。2.2 pF 方案此时总反馈电容为 2.24 pF，得到最小相位裕量。该方案的最小带宽出现在另一端，结电容 10 pF、总反馈电容 2.66 pF。只计算最大结电容会漏掉这一工况。

### 暗室通过后再提高背景光

把已装值设为 2.2 pF，保持 2 nA 暗电流和 10 Hz 至 500 kHz 积分频带不变。令光生电流依次为 0、1、2 µA，最大输出噪声分别为 45.56、61.25、73.67 µV RMS。到 2 µA 时给定候选都无法同时满足约束。先核查光路背景、所需信号带宽和后级滤波，再决定调整跨阻或运放。

### 独立核算

设 A0 为直流开环增益，τ 为 A0/(2π GBW)，tn 为 Rf(Ci+Cf)，tf 为 Rf Cf。以低频增益归一化，信号跨阻和运放输入电压噪声通道共享二阶分母。

```text
D(s) = 1 + s(τ + tn + A0 tf)/(1+A0) + s² τ tn/(1+A0)
Zt(s) = −Rf A0 / [(1+A0) D(s)]
He(s) = A0 (1+s tn) / [(1+A0) D(s)]
```

脚本以直流跨阻为基准计算半功率带宽及峰值，分别积分各白噪声源的输出方差。独立的 [ngspice 网表](../assets/tia.cir) 固定在结电容 40 pF、总反馈电容 2.24 pF，用交流注入核对交越、相位、峰值及带宽，用 .noise 核对输出噪声。计算值约 61.249 µV RMS，ngspice 47 约 61.252 µV RMS。修改 JSON 不会改变此基准网表。

上述公式适用于并联电阻无限大的原始输入格式。所有模式均假设偏置源和同相端为交流地，忽略低频闪烁噪声、额外运放极点、输出负载和饱和。对强背景光、低频测量或较长电缆，应补充实际器件模型与台架测试。

## 按偏置配对光电二极管参数

[双工况示例](../assets/tia-shunt.json) 用 `diode_cases` 替代顶层的 `diode_pf` 和 `dark_na`。每个工况填写同一工作点的结电容 `diode_pf`、小信号并联电阻 `shunt_ohm` 和暗电流 `dark_na`。不要用偏压除以暗电流估算微分电阻。脚本将每组参数与反馈电容上下限组合，温度和光电流保持一致。示例为合成数据。

令 b = 1 + Rf/Rsh。直流噪声增益为 b，脚本要求 A0 > b 才能计算环路交越。沿用上文符号，有

```text
NG(s) = (b+s tn)/(1+s tf)
D(s) = 1 + s(b τ + tn + A0 tf)/(b+A0) + s² τ tn/(b+A0)
Zt(s) = −Rf A0 / [(b+A0) D(s)]
He(s) = A0 (b+s tn) / [(b+A0) D(s)]
```

并联电阻的单边热噪声电流功率谱密度为 4kT/Rsh，经 Zt 积分后单列在 `contributions_uv.shunt`。参见 [Hamamatsu 光电二极管技术说明第 6 页](https://www.hamamatsu.com/content/dam/hamamatsu-photonics/sites/documents/99_SALES_LIBRARY/ssd/si_pd_kspd9001e.pdf#page=6)。若实测总噪声已经包含热噪声与散粒噪声，避免重复相加。

从仓库根目录生成计算结果和工程报告。

```sh
python3 ee-analog-precision/scripts/tia.py ee-analog-precision/assets/tia-shunt.json
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/tia-shunt.json --out tia-check
```

在 low_bias、总反馈电容 2.24 pF 时，100 kΩ 并联电阻贡献 29.23 µV RMS，10 Hz 至 500 kHz 总噪声为 67.711 µV RMS。[独立网表](../assets/tia-shunt.cir) 在 ngspice 47 中得到 67.714 µV RMS。若预算为 65 µV RMS，忽略并联电阻会误判通过。最小带宽出现在 high_bias、总反馈电容 2.66 pF，约 703 kHz。

## 短光脉冲在采样时是否已经稳定

[TI TIDUEL3A 第 3 节](https://www.ti.com/lit/ug/tiduel3a/tiduel3a.pdf#page=13) 展示了不同脉宽下的实测波形。下面用合成参数检查一个从稳态出发的矩形光电流脉冲。运行两条命令均预期返回 1，表示当前电容超限。

```sh
python3 ee-analog-precision/scripts/tia.py ee-analog-precision/assets/tia-pulse.json
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/tia-pulse.json --out pulse-check
```

- `pulse.delta_ua` 是流入求和节点的正增量，`width_ns` 为脉宽。以负的直流跨阻乘以增量得到目标输出变化量。`photo_ua` 仍用于稳态噪声计算。
- `capture_ns` 的两个端点从电流上升沿算起，须在脉宽内。误差为实际输出变化量减去目标变化量。`recovery_ns` 从下降沿算起，误差为相对初始基线的残余。两个窗口可分别退化成单个时刻。
- `max_capture_pct` 和 `max_recovery_pct` 均以目标幅度的绝对值为分母。脚本把二阶响应的位移和速度传递到下降沿，再分别求窗口端点及首个内部极值。欠阻尼时后续极值幅度递减，临界或过阻尼时最多一个内部极值。

在两沿后 750 至 1400 ns 的窗口内，2.2 pF 方案虽通过频域和噪声筛查，最差采样误差和恢复残余仍分别达到 8.42% 和 8.36%。[ngspice 瞬态网表](../assets/tia-pulse.cir) 可复核 low_bias、总反馈电容 2.24 pF 下的这两个峰值。将外接电容改为 2.4 pF，所列工况均通过 6.5% 示例限值。该单次脉冲算例仅用于线性小信号筛查，未覆盖重复脉冲累积、压摆率、过载恢复、ADC 采样反冲及光源有限边沿。

## 重复照明和周期稳态

在 [周期输入](../assets/tia-periodic.json) 中，`pulse.period_ns` 表示相邻光电流上升沿的间隔。上升沿后检查采样，下降沿后检查恢复。恢复窗口必须在下一次脉冲到来前结束，允许恰好落在下一上升沿。若实际系统交替驱动不同光源，先按 [ADI 光学传感器教程](https://www.analog.com/en/resources/technical-articles/tutorial-improve-sensor-performance-and-snr-in-pulse-oximeter-designs.html) 核对每路照明及暗场间隔。本示例只适用于等幅、等宽、等周期的单路脉冲。

对每个反馈电容与传感器工况，令 z 为上升沿处相对高电流目标的归一化输出误差及其归一化时间导数，M(t) 为该二阶系统的自由响应矩阵。导通结束时相对基线的状态为 M(on)z + [1,0]ᵀ。下一上升沿前的状态与本次相同，故可直接解

```text
(I − M(period)) z = −(I − M(off)) [1,0]ᵀ
```

`pre_edge_mv` 是稳态上升沿前相对无脉冲基线的输出偏差。限值和选型按周期稳态执行，`first` 保留同工况从静止起步的首拍，仅供对照。若要求首拍也达标，去掉 `period_ns` 单独运行一次。两种结果都不能保证启动中间每一拍满足限值。

```sh
python3 ee-analog-precision/scripts/tia.py ee-analog-precision/assets/tia-periodic.json
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/tia-periodic.json --out periodic-check
```

示例采用 800 ns 脉宽和 1600 ns 周期。两条命令均应返回 1。low_bias、总反馈电容 2.24 pF 时，首拍采样误差为 8.42%，周期稳态为 9.18%，超出 9.15% 的演示限值。[独立瞬态网表](../assets/tia-periodic.cir) 在第 20 拍核对峰值和上升沿前电压。这个周期数只用于该网表，实际电路需检查相邻周期是否已收敛。

## 首拍和稳态之间的超限

在周期输入的 `pulse` 内加入 `startup_cycles`（1 至 10000 的整数）。脚本从静止状态开始逐拍传递输出和速度，分别比较前 N 拍及周期稳态的采样和恢复误差。`capture.cycle` 和 `recovery.cycle` 从 1 计数，null 表示稳态为最差或与最差值相同。每个窗口的时间仍相对本拍对应的电流边沿。

[启动示例](../assets/tia-startup.json) 和 [独立网表](../assets/tia-startup.cir) 使用 850 ns 脉宽、1350 ns 周期。运行下列命令均应返回 1。

```sh
python3 ee-analog-precision/scripts/tia.py ee-analog-precision/assets/tia-startup.json
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/tia-startup.json --out startup-check
```

在 low_bias、总反馈电容 2.24 pF 下，上升沿后 830 至 850 ns 的最大采样误差从首拍 8.122% 上升到第二拍 8.175%，稳态为 8.156%。故意把演示限值放在两者之间的 8.165%，可以复现只看首拍和稳态造成的漏判。实际设计应使用系统分配的误差预算。

**后续拍的判定范围**　启用启动检查后，候选方案必须同时满足前 N 拍、稳态和后续误差上界，才能进入推荐列表。若前 N 拍与稳态均未超限，但 `tail_confirmed` 为假，`sampled_status` 为 `unconfirmed`，命令返回 3。检查 `tail_unconfirmed` 指出的窗口并增加 N 复核。单凭上界超出预算不能断言实际超限。已观察到超限时优先返回 1，若后续拍仍未确认，保留 `incomplete=true`。

将启动示例的 `startup_cycles` 改成 1。2.2 pF 方案的采样上界约为 8.6285%，工具会返回 3 并推荐 2.4 pF。改成 2 即可确认第二拍实际超限。工程报告还会针对 `installed.worst.capture_pct.value` 和 `installed.worst.recovery_pct.value` 的项目级上限复核后续拍。工具内部选型使用输入 JSON 的预算，若项目预算更严，应同步到输入文件后重新选型。

上界来自同一工况下启动轨迹与周期轨迹的差。令 x 为归一化输出差，v 为对归一化时间的导数，a 为阻尼比。两条轨迹受到相同激励，故差值满足齐次方程，(x² + v²) 的导数为 −4av²。第 N+1 拍开始时的 100√(x² + v²) 加上各自稳态窗口的最大绝对误差百分比，即得 `tail_upper_pct`。各工况分别计算后再取最大值。此界仅适用于当前线性模型及不变的脉冲序列，未计入元件漂移、随机噪声及浮点舍入误差。
