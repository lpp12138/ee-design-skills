# I²C 上拉电阻与示波器验证

分别评估 SDA、SCL。先画出电源域、支路、连接器和每个上拉，标明谁会拉低哪根线。SDA 要覆盖控制器写数据、目标器件应答和读回数据，SCL 要考虑会延长时钟低电平的器件。每次只分析同一电源域内、可看作集中电容的开漏总线段。

## 选择工作档位

按 [NXP UM10204 Rev. 7.0 表 10、表 11 及图 38](https://www.nxp.com/docs/en/user-guide/UM10204.pdf#page=43) 核查器件输出级与总线时序。下表列出常用总线条件。若器件有额外限制，取适用要求的交集。

| 档位 | SCL 上限 | 上升时间 | 下降时间上限 | 每线电容参考上限 | SCL 低 / 高最短时间 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 标准 Sm | 100 kHz | ≤ 1000 ns | 300 ns | 400 pF | 4.7 / 4.0 µs |
| 快速 Fm | 400 kHz | 20–300 ns | 300 ns | 400 pF | 1.3 / 0.6 µs |
| 快速增强 Fm+ | 1 MHz | ≤ 120 ns | 120 ns | 550 pF | 0.5 / 0.26 µs |

Fm 下降时间还有下限 `20 ns × VDD / 5.5 V`，Fm+ 向下兼容 Fm 时也要核对该下限。混用高速器件、串联阻尼、超出表列电容时，阅读表 11 脚注 5–9 及第 7.2 节，结合供电与工作频率重新分析。表中的电容上限并不保证一定能用无源电阻实现该档时序。

## 从两个相反的角点确定阻值

依据 [TI SLVA689A 第 2–3 页](https://www.ti.com/lit/an/slva689a/slva689a.pdf#page=2)，单极点充电在 0.3 VDD 到 0.7 VDD 之间的用时为 `tr = ln(7/3) × R × Cb ≈ 0.8473 × R × Cb`。R 用 kΩ、Cb 用 pF 时，tr 直接得到 ns。这里假设上拉电源等于 VDD，漏电可忽略。

1. **最强上拉**。对每个拉低端，从数据手册读取全温和电源范围内成对保证的 VOL 上限与 IOL 灌电流，核对接收端低电平门限。取各端 `(Vpull_max − VOL_max) / IOL` 中的最大值作为等效电阻下限。IOL 用 mA 时结果为 kΩ。额外流入的漏电流需先从可用灌电流中扣除。Fm 另取 `20 ns / (0.8473 × Cb_min)`，两项取大。
2. **最弱上拉**。将引脚、走线、连接器、线缆、外设和测量探头的电容按单线相加。等效电阻上限为 `tr_max / (0.8473 × Cb_max)`。检查高电平漏电压降和 VIH 裕量，若高电平终值明显偏离 VDD，应改用实际终值和门限重新求解。
3. **装配与偏差**。同电源的并联上拉按 `R = 1 / Σ(1/Ri)` 合并，分别取每颗电阻的最小值和最大值，含温漂与容差。遍历外接模块插拔、内部上拉开关等配置，并同步调整电容和驱动器清单。阻值窗口为空时，先定位限制项，再调整负载、分段或改用器件均支持的低速档。

举例，Fm、3.3 V ±5%、VOL ≤ 0.4 V @ 3 mA、每线 80–150 pF。最小电阻由灌电流限制到约 1.022 kΩ，最大约 2.361 kΩ。2.2 kΩ ±5% 实际范围 2.09–2.31 kΩ，最慢上升约 293.6 ns。若原预算未含探头，额外 10 pF 就会把预测值推到约 313.2 ns。记录测量负载才能区分板上问题和探头影响。

## 把漏电流计入阻值窗口

沿用 [TI SLVA689A 第 3 页](https://www.ti.com/lit/an/slva689a/slva689a.pdf#page=3) 的 30% 和 70% 门限。以下是本工具对单极点模型的扩展。假设所有器件与上拉共用 VDD，漏电在关注的电压和温度范围内有已知界限。查看器件引脚、连接器、探头和保护器件的规格，按同一装配状态汇总每根线的最坏值。不要拿两个方向的最大值相抵。

- 顶层填写最低供电 vdd_min_v 和最高供电 vdd_max_v。在 scl 或 sda 下添加 leakage 对象。into_bus_ua 是注入总线的最大电流，out_of_bus_ua 是从总线抽走的最大电流。两项均填非负 µA。只有绝对值界限时两项都填该上界。省略整条线的 leakage 时仍按零漏电计算。
- 低电平时，最大灌电流需求为 (VDDmax − VOL) / Rmin 加注入电流。iol_ma 应填原始保证值，避免重复扣除。
- 释放后以流出为正，令 V∞ = VDD − I × R。按秒、欧姆、法拉和安培计算，tr = RC × ln[(V∞ − 0.3 VDD) / (V∞ − 0.7 VDD)]。最慢角点取最大 R、最大 C 和最大流出，最快取最小 R、最小 C 和最大注入。两者均取 VDDmin，因为漏电压降占供电的比例此时最大。阻值窗口通过二分求解，并折算回标称并联等效电阻。
- high_min_v 给出最弱上拉时的模型终值。high_margin_v 是相对 0.7 VDD 的余量。余量不为正时，rise_max_ns 为 null，工具同时标记 high 和 rise_max。注入电流用尽灌电流预算或无法满足最短上升时间时，nominal_min_ohm 为 null，feasible 为 false。
- 恒流界限用于估计门限之间的充电时间。若外推到电源轨以外，终值不代表实际钳位电压。器件 VIH 另有规定时单独核对。存在掉电反灌、跨域电平转换、主动上拉或非线性钳位时需用对应模型复核。

在 ee-pcb-layout 目录运行[漏电配置](../assets/i2c-leakage.json)与[独立网表](../assets/i2c-leakage.cir)。第一条命令预期返回 1。

```sh
python3 scripts/i2c.py assets/i2c-leakage.json
ngspice -b assets/i2c-leakage.cir
```

SDA 两颗 4.7 kΩ 并联，公差 ±5%，电容 100–140 pF，供电 3.135–3.465 V。示例假设最大注入 25 µA、最大流出 40 µA。ngspice 分别得到 181.90 ns 和 315.10 ns，高电平终值约 3.0363 V。最慢角点超过 Fm 上限，建议的标称等效窗口约 1.085–2.245 kΩ。保持其余条件不变，改用一颗 2.2 kΩ 后预测最慢 293.55 ns，余量约 6.45 ns。网表参数固定，修改配置后请同步调整网表并在板上复测。

## 在板上验证

- 在驱动端和最远接收端选测点，记录板版次、供电实测值、温度、器件组合、探头输入电容、带宽与采样率。使用短接地弹簧，确认时间分辨率足以观察最短边沿。
- 用对应供电的 30% 和 70% 设定绝对电压门限，分别量上升和反向下降。避免使用示波器默认的 10%–90% 或随异常峰值变化的门限。保留原始采样和最差边沿时间戳。振铃反复越阈时检查原波形和接收端行为。
- 按实际拉低方分别测量稳定区 VOL，核对 SCL 高低时间、数据建立与保持、起停和 ACK 时序。对未达到门限的波形单独记录，不能从已完成的边沿推断全部事务合格。
- 若边沿接近单指数，可用 `Cb ≈ tr / (0.8473 × R)` 回算带探头的电容，与设计预算交叉检查。存在主动上拉、边沿加速器、双向电平转换、分布参数或多段斜率时，改用对应器件模型并分段实测。此方法也不覆盖 Hs、UFm 或 I3C。

## 运行选型与采样检查

在 ee-pcb-layout 目录运行，前两条验证同一个 SDA 角点，最后一条加入故意超限的合成采样，预期退出码为 1。

```sh
python3 scripts/i2c.py assets/i2c.json
ngspice -b assets/i2c.cir
python3 scripts/i2c.py assets/i2c.json --scope assets/i2c.csv --vdd 3.3
```

[配置](../assets/i2c.json) 中 mode 可取 standard、fast 或 fast-plus。vdd_max_v 为最坏上拉电压。每线的 pullups_ohm 列出同时装配的标称电阻，tolerance_pct 为统一的对称偏差百分数，偏差不同时可用最大值保守估算。cb_pf 按最小、最大排列。vol_max_v 与 iol_ma 填入决定阻值下限的同一组保证值。Fm+ 需要向下兼容 Fm 时将顶层 fm_compatible 设为 true，启用相应的下降时间下限。

- design 下的 nominal_min_ohm 和 nominal_max_ohm 为考虑容差后的**标称并联等效阻值**窗口。feasible 表示存在满足所列约束的阻值，status 表示所选装配的结果。若窗口为空，检查灌电流与上升时间是否冲突。超出表列电容时也会标为不可行，具体例外需另行评估。
- [网表](../assets/i2c.cir) 固定为 SDA 示例的两个 4935 Ω 与 140 pF。修改 JSON 不会改动网表。预测与仿真均为 292.7 ns，二者共享理想 RC 假设。
- [CSV](../assets/i2c.csv) 使用递增秒数 time_s 和两列电压 scl_v、sda_v。--vdd 填入捕获时的实际供电。每个完整边沿按门限两侧样本线性插值，worst_ns 和 fastest_ns 分别记录最慢和最快时间，at_s 和 fastest_at_s 定位对应边沿的起始门限。示例 SDA 上升最慢 350 ns。优先核实探头、负载清单和电阻实装值。
- 两门限之间没有内部样本时计入 coarse_count，截断或折返计入 incomplete_count。缺少完整边沿或有上述情况时保留 incomplete 标志。max_gap_ns 为已解析边沿内最大的采样间隔，仅一个内部样本仍可能有显著插值误差。默认只检查边沿。需要 SCL 时序时另加 --clock。加 --data-setup 可筛查建立时间。用 --data-hold-ns 检查外部保持下限。用 --decode 查看 7 位事务，起停时序和实际设备语义仍需单独验证。
- 退出码 0 表示所选检查范围内满足要求，1 表示已发现超限，2 表示输入或执行错误，3 表示未发现超限但采样证据不足。省略 --scope 和 --vdd 时只评估设计参数。

## 检查时钟脉宽与最快周期

抓取包含连续读写的 SCL、SDA。保留完整脉冲和高低平台，避免拼接分段采集。用以下命令分析[合成时钟样例](../assets/i2c-clock.csv)，预期退出码为 1。

```sh
python3 scripts/i2c.py assets/i2c.json --scope assets/i2c-clock.csv --vdd 3.3 --clock
```

按 [NXP UM10204 表 11 和图 38](https://www.nxp.com/docs/en/user-guide/UM10204.pdf#page=45) 分别计算。clock 中各项的 minimum_ns 是实测最短时间，limit_ns 是对应下限，at_s 是该项最短区间的起点。

| 项目 | 起点到终点 | 示例最短 | Fm 下限 |
| --- | --- | ---: | ---: |
| high | 上升 70% 到下降 70% | 500 ns | 600 ns |
| low | 下降 30% 到上升 30% | 1700 ns | 1300 ns |
| period | 相邻两次下降 30% | 2500 ns | 2500 ns |

三个下降沿的 30% 交点分别在 1.2、3.7、6.4 µs，得到 2.5 和 2.7 µs 两个周期。clock.max_hz 为最短周期的倒数，恰好 400 kHz。回到示波器的 3.1–3.6 µs 窗口，检查第二个高电平。它比要求短 100 ns。应结合控制器的高低计数配置、时钟源和实测上升时间分析。

至少需要两个完整下降沿及中间的上升沿才能计算周期。采样过粗或边沿折返会中断计时，interruptions 计数增加，前后片段不会合成周期。已确认的超限仍保留。长时间空闲和时钟拉伸可能延长所量区间，此检查没有识别事务边界，也不能从平均频率推断逐个脉冲合格。

## 排除跨采样缺口的假周期

先核实导出格式。若示波器以固定间隔记录原始样点，可根据采样率、时间戳取整误差和允许的缺样数给出 `--max-gap-ns`。例如每 50 ns 采样一次，时间戳精确到 1 ns 且不允许丢点，可选 51 ns。变步长仿真应按需要解析的最短事件另定上限。仅保留电平跳变的压缩记录无法证明平台连续性。该参数是采集质量要求，与总线规范的边沿限值分开。

在 ee-pcb-layout 目录检查[合成缺口样例](../assets/i2c-gap.csv)，预期退出码为 3。这里的 500 ns 只用于演示分段逻辑。

```sh
python3 scripts/i2c.py assets/i2c.json --scope assets/i2c-gap.csv --vdd 3.3 --clock --max-gap-ns 500
```

- 每对相邻时间戳都参与检查，包括两个通道电压均未变化的区间。恰好等于限值时保留。超限时同时中断两条线，下一样点重新确定电平，禁止跨缺口插值或累计脉宽、周期。
- sampling.gaps 记录超限间隔总数。first_gap 指向第一处，worst 指向最长采样间隔，即使没有缺口也会给出最长间隔。end_line 是间隔终点在 CSV 中的行号，含标题行。
- 本例第 15 至 16 行从 2.3 µs 跳到 3.4 µs。两个 600 ns 高电平仍可测量，跨缺口的低电平和周期均不计，max_hz 为 null。没有最大间隔约束时，同一文件会报告 400 kHz。
- 无需开启 --clock 也能检查缺口。只要出现缺口，incomplete 就为 true，已确认超限的结果仍返回 1。未提供 --max-gap-ns 时沿用原有边沿检查，不验证平台采样间隔。即使检查通过，仍可能漏掉采样点之间的窄脉冲。

## 测量数据建立时间

在同一接收端同步采集 SCL、SDA，先用共同信号核对通道延时差，记录探头负载与插值误差。按 [NXP UM10204 Rev. 7.0 表 11 与图 38](https://www.nxp.com/docs/en/user-guide/UM10204.pdf#page=44)，tSU;DAT 从 SDA 上升达到 70% 或下降达到 30% 开始，到 SCL 上升离开 30% 为止。Sm、Fm、Fm+ 下限依次为 250、100、50 ns。按实际总线档位选择，包括应答位。若接收器要求更严，另按器件规格核对。

在仓库根目录运行以下两条命令。直接分析和[项目报告](../../ee-sim-verify/assets/i2c-setup.json)均预期返回 1。

```sh
python3 ee-pcb-layout/scripts/i2c.py ee-pcb-layout/assets/i2c.json \
  --scope ee-pcb-layout/assets/i2c-setup.csv --vdd 3.3 --max-gap-ns 25 --data-setup --clock
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/i2c-setup.json --out review
```

[合成波形](../assets/i2c-setup.csv) 的最短时钟周期为 2500 ns，高低电平分别为 760 和 1660 ns。第一次 SDA 跳变提前 150 ns。第二次下降在 3.925 µs 达到 0.99 V，SCL 于 4.000 µs 上升至同一门限，建立时间仅 75 ns。检查数据驱动器的输出延时、两线负载差和控制器的低电平时长。改动后复测双向传输和 ACK。

- --data-setup 要求显式指定 --max-gap-ns。--clock 可独立选用。data_setup.count 只统计测到 SDA 跳变的完整脉冲。取进入采样高电平前最后一次有效跳变，负值表示 SDA 在 SCL 离开低门限后才有效。worst 保存最差起止时间和裕量。
- SDA 保持同一电平时，从可确认的 SCL 低电平开始计算稳定时长下界。满足下限的脉冲单列为 stable_pulses，最小下界为 stable_min_ns。仅有此类脉冲时无法验证跳变，返回证据不足。
- SCL 高电平期间单次 SDA 跳变列入 control_candidates，排除该脉冲并人工确认 START、重复 START 或 STOP，也可能存在意外跳变。重复越阈、未完成脉冲和缺口会打断判断。interruptions 记录中断，已有的超限仍保留。建立时间检查无法确认地址、应答归属或完整事务合规性。

## 测量数据保持时间

按 [NXP UM10204 Rev. 7.0 表 11、脚注 1–3 与图 38](https://www.nxp.com/docs/en/user-guide/UM10204.pdf#page=44)，在接收端测量 SCL 下降到 30% VDD 至 SDA 首次离开原有效电平的间隔。SDA 上升时取 30%，下降时取 70%。Sm、Fm、Fm+ 普通 I²C 器件的外部 tHD;DAT 下限均为 0 ns。若 SDA 先进入不确定区，得到负保持时间。临界值必须结合通道时延差、探头误差和采样分辨率复测。

在仓库根目录运行[合成波形](../assets/i2c-hold.csv)与[报告示例](../../ee-sim-verify/assets/i2c-hold.json)，两条命令都应返回 1。

```sh
python3 ee-pcb-layout/scripts/i2c.py ee-pcb-layout/assets/i2c.json \
  --scope ee-pcb-layout/assets/i2c-hold.csv --vdd 3.3 --max-gap-ns 20 --clock --data-hold-ns 0
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/i2c-hold.json --out review
```

第一次保持时间为 120 ns。第二次 SDA 在 3.185 µs 下降离开高门限，SCL 在 3.210 µs 才到低门限。保持时间为 −25 ns，尽管 SDA 在 3.225 µs 才完全进入低电平。复查控制器输出延时、SCL 下降斜率、接收端位置及两通道偏斜。延后数据输出后，必须同时检查下一位的建立裕量。

- --data-hold-ns 指定非负保持下限，须提供 --max-gap-ns，可与 --data-setup 同时使用。仅在器件手册采用相同参考门限时直接代入更严格的外部要求。引脚波形无法验证器件内部保持能力。
- data_hold.worst 给出 SCL 低门限、SDA 起始与结束交点和保持裕量。低电平期间没有跳变且满足观察时长的完整区间计入 stable_intervals，不能推断实际跳变时刻。未测到任何可配对跳变时证据不足。采样中断、低电平内多次跳变或截断会保留中断标记。
- 本项只筛查外部保持下限，未核验数据或应答有效时间上限、时钟拉伸、起停时序和 CBUS 特例。捕获应覆盖完整的下降沿、后续数据位及应答，另用协议解码结果核对每次转换的驱动方。

## 从采样波形解码组合读取

按 [NXP UM10204 第 3.1.4–3.1.6 节](https://www.nxp.com/docs/en/user-guide/UM10204.pdf#page=9) 识别 START、STOP 和第九个应答时钟，再按[第 3.1.10 节](https://www.nxp.com/docs/en/user-guide/UM10204.pdf#page=13) 核对地址与传输方向。在接收端同步记录两线，保留起始前与终止后的空闲电平。以下命令在仓库根目录执行。

```sh
python3 ee-pcb-layout/scripts/i2c.py ee-pcb-layout/assets/i2c.json \
  --scope ee-pcb-layout/assets/i2c-read.csv --vdd 3.3 --max-gap-ns 100 \
  --decode --clock --data-setup --data-hold-ns 0
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/i2c-read.json --out review
```

[合成波形](../assets/i2c-read.csv) 刻意使用线性斜坡和已知中点。100 ns 间隔用于复现该样例，实际测量需提高采样率并验证门限附近的分辨率。

| 片段 | 总线上首字节 | 7 位地址 | 数据与应答 |
| --- | --- | --- | --- |
| START 后写入 | 0xA0 | 0x50 | 地址 ACK，写 0x12，目标 ACK |
| 重复 START 后读取 | 0xA1 | 0x50 | 地址 ACK，读 0x5A，控制器 NACK，随后 STOP |

- decode.transactions 中每项覆盖 START 至 STOP。重复 START 分隔 segments。address 保存十进制 7 位地址，示例为 80。direction 给出读写方向。address_ack_s 与 data 中各项的 ack_s 记录第九个时钟上升达到高门限的时刻，方便回看交接位置。
- --decode 单独启用时只核对可解码性，需同时提供 --max-gap-ns。NACK 的验收取决于操作目的。[项目示例](../../ee-sim-verify/assets/i2c-read.json) 要求至少一笔完整事务、地址和写数据均有应答、已应答的读取以 NACK 结束。轮询忙设备时应按器件协议调整验收条件。此配置没有自动比对预期地址或载荷。
- 时钟高电平期间的 SDA 跳变会取消暂存的数据位，按起停条件处理。缺口、模糊边沿、字节不完整或缺少 STOP 时丢弃未完成事务，从下一次可识别的 START 重新解码。interruptions 记录中断总数，issues 保留前 32 条原因。若捕获同时含有完整事务和中断，保留完整结果并标记证据不足。
- 仅支持普通 7 位地址 0x08–0x77。保留地址、十位寻址和 NACK 后未重新起始就继续传输的数据不纳入完整事务。工具无法从电压单独确定驱动器身份、总线仲裁或寄存器含义。需要单独检查起停时序、线路干扰和目标器件协议。

## 按预期事务核对寄存器读回

先用器件手册确认地址脚、电源状态、寄存器宽度、总线字节顺序和动态字段。触发点放在第一笔预期事务之前，记录至最后一个 STOP 之后。以下[测试计划](../assets/i2c-expect.json)针对合成数据，未对应真实器件。两条命令都从仓库根目录执行，预期返回 0。

```sh
python3 ee-pcb-layout/scripts/i2c.py ee-pcb-layout/assets/i2c.json \
  --scope ee-pcb-layout/assets/i2c-read.csv --vdd 3.3 --max-gap-ns 100 \
  --expect ee-pcb-layout/assets/i2c-expect.json
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/i2c-expect.json --out review
```

```json
[
  [
    {"address": 80, "write": [18]},
    {"address": 80, "read": [90]}
  ]
]
```

- 外层数组依次列出完整事务。内层数组的相邻段由重复 START 连接，末尾为 STOP。每段填写十进制 7 位地址及 write 或 read 字节数组。示例要求先写 0x12，再读回 0x5A。若控制器插入 STOP，将出现事务结构差异。
- 默认地址应答，写数据均 ACK，读数据仅最后一个字节 NACK。可用 address_ack 和 last_ack 布尔值显式覆盖。预期地址无应答时填空数据数组并设 address_ack 为 false。若项目还设置了全局 NACK 数量限制，需同步核对两者是否一致。
- 默认逐位比较。只对读段允许 masks 数组，每个字节一个 0–255 掩码，比较双方与掩码按位与的结果。比如期望 0x51，实测 0x5A，在掩码 255 下不符，掩码 240 下相符。只有低四位确属不参与验收的动态字段时才应使用后者。掩码 0 仍核对长度和应答。报告保留生效判据，compare.py 会识别同一路径下掩码的变化。
- --expect 自动启用解码，要求 --max-gap-ns。expectation.compared_count 表示从捕获开头按顺序完成比对的事务数。issues 最多列出前 32 处差异，事务、段和字节从 1 编号。数据差异附带原始值、掩码与该字节首位采样时刻。mismatches 统计全部差异字段。
- 首次解码中断后停止位置比对，仍保留后续完整解码。已证实的差异和完整事务数量超出计划返回 1。缺失事务或发生中断且无已证实差异时返回 3。不要用额外的轮询事务填补缺失读数。执行前需限定捕获窗口，工具不会自动跳过无关的总线流量。
