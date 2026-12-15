# 多路 SAR ADC 切换后的建立误差

同一传感器紧跟高电压通道时偏高，紧跟低电压通道时偏低，先检查采样电容的残余电荷。比较固定通道连续采样和实际轮询时，保留每次转换的通道编号、顺序、采集窗和原始码。

## 确认电容的位置与初值

这里假设每个通道在多路开关**之前**各有一个戴维南电压源 Vs、串联电阻 Rs 和对地电容 Ce。通道共用一个采样电容 Ch，选中时经导通电阻 Ron 接入。断开时，Ch 保持上次采集结束时的电压。源电压在扫描中视为常数。

先查目标器件的输入等效图和当前模式。[ADI AD4693/AD4694 数据手册第 25 页](https://www.analog.com/media/en/technical-documentation/data-sheets/ad4693-ad4694.pdf#page=25) 对比了传统多路采样和预充电结构。启用预充电、转换后复位到固定电位、每路独立采样保持时，都需修改初始条件。外部 MUX 后共用驱动器和 RC 的电路还存在共享节点的大信号建立过程，参见 [ADI 多路数据采集系统分析](https://www.analog.com/en/resources/analog-dialogue/articles/demystifying-data-acquisition-systems.html)。

## 区分采集与恢复

按 [TI SBAA531 输入模型](https://www.ti.com/document-viewer/lit/html/SBAA531/GUID-C628EB31-82F2-49EE-9BCE-BC451204DC7F)，采集窗内开关闭合。令 Ve、Vh 分别为外部电容和采样电容的电压，使用 Ω、F、s 计算。

```text
Ce × dVe/dt = (Vs − Ve)/Rs − (Ve − Vh)/Ron
Ch × dVh/dt = (Ve − Vh)/Ron
采集结束误差 = Vh − Vs
```

转换期间开关断开，Ch 不再跟踪输入。每个未被选中的 Ce 都在向自身的 Vs 恢复，经过时间 t 后残差为原残差乘 exp[−t/(Rs Ce)]。同一路的恢复时间包括自身转换和其他通道占用的时间。延长转换间隔可改善外部电容恢复，但不能将这段时间加到 Ch 的采集窗内。

若电荷均分远快于外部源补电，可先用 (Ce Ve + Ch Vh)/(Ce + Ch) 粗估共享后的电压。例如 Ce 为 1 nF、初始 0.5 V，Ch 为 10 pF、初始 3 V，则共享后约为 0.52475 V，高出 24.75 mV。这只是快速阶段末的估算，最终误差还取决于采集窗和补电速度。增大 Ce 减小瞬时扰动，也会延长外部恢复时间，参见 [TI SPRACV0A 电荷共享与跟踪误差](https://www.ti.com/lit/an/spracv0a/spracv0a.pdf#page=9)。

## 验证首样与后续样本

1. 用两个合法输入电平做高到低、低到高切换。对同一目标通道分别记录首样、第二样和连续采样基线。核对转换命令与返回码的流水延迟，避免把上一通道的结果标到当前通道。
2. 比较 A→B 和 A→B→B。第二种顺序即使丢弃第一次 B 的码，也必须计算它对 Ce 和 Ch 的影响及占用的时间。若 Ce 尚未恢复，第二样仍可能超限。逐项改变采集窗、通道顺序和源阻抗，比较有效采样率和保留样本的最坏误差。
3. 分开检查上电首轮和重复扫描稳态。将误差除以满量程跨度 / 2ⁿ 得到 LSB，扣除其余[确定性误差预算](bench.md#用脚本分配确定性误差预算)。实测时记录探头输入电容，检查驱动器压摆率、开关注入、漏电、基准扰动及传感器变化，这些效应需另行验证。

## 本地复算

从仓库根目录运行。第一条比较三种扫描方案，直接交替超出预算，预期退出码为 1。第二条用独立开关网表复算 A、A、B、B。

```sh
uv run ee-analog-precision/scripts/mux.py ee-analog-precision/assets/mux.json --include-startup
ngspice -n -b ee-analog-precision/assets/mux.cir
```

[示例配置](../assets/mux.json)为单极性 14 位、4.096 V 跨度，1 LSB 为 250 µV。sample_pf 为共用采样电容，switch_ohm 为选通电阻。转换期间所有开关断开 conversion_ns，包含空闲时间。各通道用 voltage_v、source_ohm、shunt_pf 描述。shunt_pf 为零时，采样电容按 (Rs + Ron) × Ch 的单极点响应建立。每个采集窗长 acquire_ns，discard 为 true 的转换只从误差统计与有效吞吐量中剔除。

脚本对每次采集求双电容微分方程的矩阵指数，转换期间分别计算各通道自由恢复。将整轮变化写成 x下一轮 = M x本轮 + b，解 (I − M)x = b 得周期稳态起点。periodic_residual_v 为复跑一轮后的最大状态偏差。首轮则从配置中的 initial_hold_v 和各通道外部电容初值开始。可在有对地电容的通道指定 initial_pin_v，范围为零至 span_v，默认已充至自身源电压。该初值并不涵盖电源爬升。

| 扫描方案 | 采集窗 | 每路保留速率 | 首轮最大误差 | 周期稳态最大误差 |
| --- | ---: | ---: | ---: | ---: |
| A、B 交替 | 1 µs | 250 kS/s | 26.564 LSB | 26.529 LSB |
| A、A、B、B，各丢首样 | 1 µs | 125 kS/s | 0.0685 LSB | 0.0685 LSB |
| A、B 加长采集 | 2.2 µs | 156.25 kS/s | 0.241 LSB | 0.241 LSB |

示例要求建立误差不超过 0.5 LSB。加长采集的方案比丢首样多保留 25% 的读数，丢首样方案的建立裕量更大。应分别核对器件可选的时间档位、转换流水线和应用最低更新率。

- slots 按顺序列出每次采集结束时刻、稳态上次保持电压、稳态采样电压、有符号误差和首轮误差。worst_slot 从 1 开始，定位稳态最差保留样本。retained_sps 按各路每周期保留的次数计算平均值，不保证相邻样本等间隔。
- 默认只按周期稳态评级。--include-startup 加入首轮判据，margin_lsb 采用两者中较差的裕量。要覆盖中间过渡轮次，按下节指定检查窗口。所有扫描通过返回 0，任一扫描超限返回 1，配置错误或无法求得周期状态返回 2。
- [ngspice 对照网表](../assets/mux.cir)用受控开关连接采样电容，在第四轮转换的保持阶段读取四个电压。B 路两个样本约为 2.993359 V 和 2.999983 V。该对照验证线性电荷转移模型。器件对采样电容的实际处理需查手册，参见 [TI SPRACV0A 附录 A](https://www.ti.com/lit/an/spracv0a/spracv0a.pdf#page=37)。

## 首轮和稳态都通过，何时开始取数？

[启动示例](../assets/mux-startup.json)保留 A，丢弃 B。A 的输入为 0.2 V，采样电容初值也是 0.2 V，第一轮 A 没有建立误差。B 的 100 pF 电容初始充至 3 V，经 100 kΩ 补电，恢复时间常数 10 µs。每轮只需 2.39 µs，B 的电容逐轮失去部分电荷，传回 A 的残留也随之变化。可对照 [TI SPRACV0A 第 2.5 节](https://www.ti.com/lit/an/spracv0a/spracv0a.pdf#page=9) 理解重复采样和恢复的关系。

| A 的转换轮次 | 1 | 2 | 3 | 4 | 5 | 6 | 周期稳态 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 误差 / LSB | 0 | 0.701 | 0.610 | 0.551 | 0.512 | 0.486 | 0.436 |

按 0.5 LSB 预算，前 8 轮中第 2 至 5 轮超限。先完整运行 5 轮需 11.95 µs，再采集 190 ns，第一笔保留数据在 12.14 µs 完成采集。转换完成和读出还需要额外时间。

```sh
# 预期退出 1，第 2 轮出现峰值
uv run ee-analog-precision/scripts/mux.py ee-analog-precision/assets/mux-startup.json --startup-scans 8
# 预期退出 0，复核第 6 至 21 轮和周期稳态
uv run ee-analog-precision/scripts/mux.py ee-analog-precision/assets/mux-startup.json --warmup-scans 5 --startup-scans 16
# 独立读取第 2、5、6 轮 A 在保持阶段的电压
ngspice -n -b ee-analog-precision/assets/mux-startup.cir
```

- 指定 `--startup-scans N` 或正数 `--warmup-scans K` 时自动启用启动评级。先执行 K 轮，再检查 N 轮，默认 K 为 0、N 为 1。预热期间所有通道按原序采样，静置等待相同时长会得到不同的电容电压。预热只增加启动延迟，连续运行的平均采样率不变。
- `startup` 给出窗口内绝对误差最大的保留样本、有符号误差、从 1 开始的绝对轮号和从启动计的采集结束时间。first_failed_scan 与 last_failed_scan 是首末超限轮次，两者之间可能有合格样本。first_scan_passed 始终描述物理第一轮。
- `passing_suffix_start_scan` 是从该轮到窗口末尾全都通过且周期稳态也通过时的最早窗口内轮号。没有这样的轮次返回 null。它只适用于给定初值和检查窗口。应扩大窗口检查更慢的恢复过程，并在源阻抗、初始电压和温度的实际范围内重复测量。
