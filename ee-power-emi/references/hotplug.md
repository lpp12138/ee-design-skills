# 直流线束接入与输入过压

[ADI AN88 第 1–3 页](https://www.analog.com/media/en/technical-documentation/application-notes/an88f.pdf#page=1) 讨论已上电适配器接入低 ESR 陶瓷电容时的过压。线束电感存储的能量会继续向输入电容充电。先核对实际接入位置和回流路径，把输入端过压、连接器浪涌和阻尼支路的脉冲负荷分开检查。

## 复现一次空载接入

在仓库根目录安装好 ngspice 后，用[电路配置](../assets/hotplug.json)与[项目模板](../../ee-sim-verify/assets/hotplug.json)运行。

```sh
python3 ee-power-emi/scripts/hotplug.py ee-power-emi/assets/hotplug.json
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/hotplug.json --out review
```

电源从 0 线性上升到 source_v，历时 rise_us，随后恒压。line_uh 和 line_ohm 是去回程合计的电感与电阻。接收端节点 pin 对地接 input_esr_ohm 串联 input_uf。damped 方案另在 pin 对地并入 damper 支路，外置电阻 ohm、电容 ESR esr_ohm、有效电容 uf 三者串联。所有电容初始电压与电感电流为零。

示例取 12 V、1 µs 上升，线束 2 µH 和 80 mΩ，主电容 10 µF 和 10 mΩ，附加 47 µF 和 30 mΩ，外置电阻 0.39 Ω。以下上限仅为演示，需替换为器件和项目允许值，并同步更新报告模板。

| 观测量 | 原电路 | 加阻尼后 | 示例上限 |
| --- | ---: | ---: | ---: |
| pin 峰值 | 20.72 V | 13.39 V | 18 V |
| 线束正向电流峰值 | 23.08 A | 28.53 A | 30 A |
| 外置电阻峰值功率 | 无 | 175.78 W | 200 W |
| 外置电阻单次能量 | 无 | 2.905 mJ | 4 mJ |

电压与电流峰值时刻分别见 pin_at_s 和 inrush_at_s。外置电阻按端电压平方除以阻值计算瞬时功率，再按实际时间间隔梯形积分。不包含电容 ESR 的损耗。对照[电阻脉冲负载检查表](https://www.vishay.com/docs/48516/_ms9702509-2401-vishaychecklistpulseload.pdf)，另查具体系列的波形、脉宽、温度、重复间隔及允许峰压。单次能量通过无法保证重复接入可靠性。

## 识别仿真窗口和步长问题

- stop_us 须超过上升时间。ngspice 最大步长取 step_ns 和上升时间的 1/20 中较小者，再减半复算。任一指标两次相差超过对应上限的 0.1%，或两次在上限两侧，标记该项 step，缩小步长再测。
- 电源稳定后，取末点相对最终平衡态的储能 E = (L i² + Σ Cⱼ (vⱼ − V源)²)/2。该无源网络的 E 只会下降。tail_bounds 用这个能量约束仿真结束后的峰值。线性组合 y = a i + Σ bⱼ (vⱼ − V源) 满足 |y|² ≤ 2E (a²/L + Σ bⱼ²/Cⱼ)。据节点电流关系求引脚电压与支路电流。电阻后续最多再耗散 E。若当前值未超限但余量不足以覆盖这些上界，标记 tail，延长窗口复核。
- baseline 仅作原电路对照，退出码评价 damped。0 表示模型内达标，1 表示已确认超限，2 表示输入或执行错误，3 表示步长或窗口仍需复核。同一方案可同时有超限和未决项。两档步长对照无法证明绝无漏峰。
- 仅适用于未启动负载、单次接入、固定线性参数。未建模触点反弹、适配器限流、预偏置、TVS、变换器启动、线缆分布效应及 MLCC 非线性。量产前按实际线束、温度和偏压复核模型，在板端同步测量输入电压与电流。

## 让同一组阻尼元件覆盖多种线束

先固定允许的阻尼组合和器件上限，再按装配、电源和温度列出实际可能同时出现的工况。不要对每个工况分别挑一个最优阻值后再汇总通过率。以下两个配置只改变电源上升时间，运行后预期退出码分别为 1、0、1。

```sh
python3 ee-power-emi/scripts/hotplug.py ee-power-emi/assets/hotplug-corners.json
python3 ee-power-emi/scripts/hotplug.py ee-power-emi/assets/hotplug-ramp.json
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/hotplug-corners.json --out corners
```

[直接接入](../assets/hotplug-corners.json) 中标称工况沿用前例。短线束取 1.5 µH、65 mΩ、11 µF 主电容，长线束取 4 µH、110 mΩ、7 µF 主电容，两者电源均为 12.6 V。cases 的每一行都给出源和主支路的实际值。可选的 scale 分别乘到每个候选的外置电阻、阻尼电容和阻尼电容 ESR 上。例如标称 22 µF 在短线束工况按 1.1 倍计算，实际值为 24.2 µF。省略 scale 时三个系数均为 1。若各系列降容曲线不同，应分组配置并按实际器件曲线复核。

| 标称外置电阻与阻尼电容 | 直接接入标称浪涌 | 直接接入短线束浪涌 | 12 µs 上升时三工况最小相对裕量 |
| --- | ---: | ---: | ---: |
| 0.39 Ω、47 µF | 28.53 A | 35.51 A | −4.18% |
| 0.68 Ω、33 µF | 26.08 A | 32.77 A | 10.72% |
| 1 Ω、22 µF | 25.06 A | 31.64 A | 11.27% |

三组直接接入时都在短线束下超过 30 A。[受控上升](../assets/hotplug-ramp.json) 假设电源在所有工况下都能实现 12 µs 线性上升。第三组在给定集合中余量最大，限制项变为短线束下约 15.97 V 的输入峰值。两组通过方案的裕量相近，应核对参数误差后再选型。此处没有建模限流器和开关管，也没有验证实际电源能否产生该上升波形。

- 每个候选在所有列出的工况下使用同一标称组合。各指标取粗细两档的观测值和结束后上界四者之最大值。最小相对裕量取所有工况及所有已配置指标中最小的 (上限 − 评估值) / 上限。worst 保留各指标的限制工况。裕量相同按配置顺序取第一组。仅评价列出的离散组合，未搜索连续区间极值。
- 至少一组全部通过时返回 0，selected 只从已通过组合中选取。pending_count 另列尚有可能通过的未定组合。没有通过组合且存在未定组合时返回 3。每组都至少有一个确认超限的工况时返回 1。两种无解或待定情形下 selected 都为 null，不能把负裕量最小的组合作为通过方案。

## 用实测电源波形替换线性斜坡

先确认测量平面。把探头接在模型中 line_ohm 和 line_uh 的上游，记录实际驱动电压和时间原点。若测量点已经在线束末端，不能再把同一线束串入模型。改变负载后，带限流或反馈的电源可能改变输出波形。此时每个候选都应重新核实激励，或改用含电源动态的联合模型。

在单工况配置或某个 cases 条目中，删除 source_v 和 rise_us，改用以下字段。路径相对配置文件所在目录解析。参见[混合工况配置](../assets/hotplug-source.json)和[合成 CSV](../assets/hotplug-source.csv)。

```json
{
  "source_trace": {
    "csv": "hotplug-source.csv",
    "max_gap_ns": 250,
    "settled_us": 2,
    "settled_span_v": 0.01
  }
}
```

- CSV 表头固定为 time_s,source_v，单位为秒和伏。截取包含零电压起始点的非负记录，核对仪器零偏，首点必须为 0,0。保留原始记录，勿直接把带预偏置的波形强制归零。时间严格递增，至少 3 点，最多 20000 点。相邻间隔超过 max_gap_ns 时拒绝仿真。
- 末尾 settled_us 窗口至少有两个原始点，计入线性插值的左端点后，峰峰值不得超过 settled_span_v。末值须为正。stop_us 应晚于最后一个采样点。未满足这些条件时返回输入错误，不能据此判定电路通过或超限。
- 按 [ngspice 手册 PWL 电压源说明](https://ngspice.sourceforge.io/docs/ngspice-46-manual.pdf#page=96) 对相邻点线性插值，最后一点之后保持末值。仿真最大步长取 step_ns 和记录时长的 1/20 中较小者，再减半复算。每次仿真从源节点回读采样点的时间和电压，verified_source_points 记录核对数量。原始文件指纹、末段波动和最大采样间隔保存在 criteria。未采到的尖峰仍然无法恢复。
- 用足够带宽和时间分辨率覆盖最快变化。末端平台检查只是本模型采用恒压延拓的前提，无法保证实际电源后续仍保持恒压。反向电流和负压需要另设限值。

从仓库根目录运行[对照项目](../../ee-sim-verify/assets/hotplug-source.json)，预期退出码为 1。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/hotplug-source.json --out source-review
```

短线束工况下，线性波形与分段波形都从 0 V 出发，在 12 µs 首次达到 12.6 V。分段波形在 2 µs 时已达到 12 V，随后缓慢上升。对 1 Ω 与 22 µF 组合，正向浪涌由线性模型的 24.62 A 增至 30.49 A，超过 30 A 示例上限。跨工况通过的组合由两组降至零组。这两条波形的 10%–90% 上升时间不同，不能仅凭最终到达时刻替代实际激励。

## 检查输入跌落与回灌

[TI SLVA730](https://www.ti.com/lit/an/slva730/slva730.pdf) 讨论上游掉电后电容储能导致的反向电流。先查负载开关是否支持反向阻断，确认其使能、关断、掉电等状态下的实际行为。本节的理想电压源可以吸收回灌电流，线束在跌落期间始终连接。断开连接器、单向供电、限流、反接保护和钳位器件都会改变该模型，应按电路拓扑单独复核。

从仓库根目录运行[跌落配置](../assets/hotplug-dip.json)和[项目示例](../../ee-sim-verify/assets/hotplug-dip.json)，预期均返回 1。

```sh
python3 ee-power-emi/scripts/hotplug.py ee-power-emi/assets/hotplug-dip.json
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/hotplug-dip.json --out dip-review
```

[合成激励](../assets/hotplug-dip.csv) 在 150 µs 时从 12 V 开始下降，1 µs 后达到 0 V，200 µs 起用 1 µs 恢复到 12 V。加阻尼后，输入峰值 13.39 V 和正向浪涌 28.53 A 低于示例上限 18 V 和 35 A。约 159.84 µs 时回灌电流达到 28.53 A，约 168.94 µs 时板端电压降到 −1.39 V。两者分别超过示例预算 5 A 和 0.3 V。此次 pulse_mj 约为 8.28 mJ，包含初次接入、跌落、恢复及其振铃期间的电阻耗散，不能直接当作单个矩形脉冲。

- 规定电源流向板端为正。reverse_a 为 max(0, −min(I线束))，negative_v 为 max(0, −min(V板端))。两项均以非负幅值输出，时间戳分别为 reverse_at_s 和 negative_at_s。未出现反向峰值时刻记为 null。
- 在 limits 中分别填写正数上限。未配置的项仍给出仿真观测值，但不参与验收、收敛判定或多工况排名。配置后同样核对两档步长和结束后的剩余储能上界。反向电流的上界与正向相同，负压幅值上界取电压扰动上界减去最终源电压后与零的较大值。
- 对照实测时统一电流探头方向与板端参考地，检查探头带宽、去偏和饱和。线性模型的负压与回灌幅度用来定位风险，不能据此推断真实保护器件的钳位电压、吸收能量或损坏情况。
