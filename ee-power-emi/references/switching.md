# 用同步电压、电流波形估算开关能量

[吸收支路工况扫描](snubber-corners.md)中，延长边沿可以改变过冲和吸收电阻功耗。边沿变慢也可能延长开关管上电压与电流同时较大的时间。比较两个驱动方案时，要让母线电压、换流电流、温度、开关频率和负载模式可比，分开记录器件端口能量、吸收支路发热及整机输入输出功率。

## 先校正电压和电流的时间差

取 VDS = VD − VS，ID 以流入漏极为正。核对电流探头方向和实际包围的支路。若测到的是电感电流或分流前的总电流，先确认换流时它与器件电流的差异。保存同次采集、同一时间基准下的原始电压与电流，记录探头倍率、带宽、偏置及示波器已应用的时延补偿。

先调零并校准增益，再用同一校准脉冲和低寄生电阻夹具比较两条测量链路的延迟。分别检查上升沿和下降沿。若电流通道相对电压通道晚 Δt，则在电压时刻 t 配对电流原始记录的 t + Δt。确认软件的正负号约定，避免重复补偿。不要在待测开关波形上强行对齐电压和电流的半幅点，这样会抹去真实的换流时序。参见 [Tektronix SiC 测量技术说明的探头时延校正章节](https://www.tek.com/en/documents/technical-brief/effective-measurement-of-signals-in-silicon-carbide-%28sic%29-power-electronics-systems)。

## 按事件定义积分窗口

开通和关断分别计算。以 [Keysight PD1500A 的双脉冲参数定义](https://helpfiles.keysight.com/sp/PD1000A/Content/PD1500A%20DPT%20Tests/DPTTermsAndDefinitions.htm) 为例，开通窗口由 ID 上升到最终平台的 10% 开始，到 VDS 降至初始平台的 10% 结束。关断窗口由 VDS 升到最终平台的 10% 开始，到 ID 降至初始平台的 10% 结束。具体比较应沿用目标数据手册的定义。记录平台取值、阈值、振铃多次穿越时的选点方式及实际起止时间。

积分窗过窄容易漏掉恢复电流或拖尾，过宽会混入导通损耗。保持同一选窗规则，分别改变窗口边界和剩余时延误差，检查结果敏感度。若窗口随阈值移动，应在每个时延假设下重新定窗。固定窗口扫描只反映波形配对的影响。

## 区分净能量与正功率积分

按 [Tektronix 双脉冲测试应用笔记第 5 页](https://map-assets.tek.com/map-assets/amr/pdf/AMR_AN_PDF_75W-61623-4_AFG_Oscilloscope_Double_Pulse_Test_App_Note_040725.pdf#page=5) 对瞬时功率积分。以下各积分均在同一事件窗口内，E返 用非负数表示回送量。

```text
p(t) = VDS(t) × ID(t)
E入 = ∫ max(p, 0) dt
E返 = ∫ max(−p, 0) dt
E净 = ∫ p dt = E入 − E返
```

例如正功率面积为 80 nJ，负功率面积为 −12 nJ，净流入为 68 nJ。取绝对值积分会得到 92 nJ，直接丢掉负功率则得到 80 nJ。负功率可能源自储能释放，也可能来自测量偏置、极性或时延误差，应保留波形并核查。

某个边沿的端口净能量还包含器件储能的变化，不能直接等同于结区发热。尤其要核对输出电容的充放电路径和 Eoss 的计入方式，避免重复相加。参见 [Infineon XDPL8221 设计指南第 33 页](https://www.infineon.com/assets/row/public/documents/24/42/infineon-designguide-leddriveric-xdpdigitalpower-xdpl8221-applicationnotes-en.pdf#page=33)。

每周期各有一次代表性的开通与关断时，可用 (Eon + Eoff) × fsw 估算两个窗口的平均功率贡献。跳脉冲、突发模式或周期间负载变化明显时，需累加实际事件并除以总观察时间。评估总损耗还要核对窗口外导通、死区、栅极驱动及其他支路，避免同一能量重复记账。

## 复算示例

从仓库根目录运行。第一条命令用 Python 标准库处理[合成 CSV](../assets/switching.csv)，慢边沿在部分时延点超限，预期返回 1。第二条命令用独立的[分段线性网表](../assets/switching.cir)复核理想对齐时的积分。

```sh
python3 ee-power-emi/scripts/switching.py ee-power-emi/assets/switching.json
ngspice -n -b ee-power-emi/assets/switching.cir
```

[示例配置](../assets/switching.json)的母线为 12 V，电流平台为 2 A。电流通道人为延迟 0.6 ns。以 1 MHz 重复频率和 33 mW 的窗口功率预算，对比 1.5 ns 与 4 ns 两种边沿。图中每根柱子为同一次时延校正下开通与关断净能量之和，虚线为每周期 33 nJ。

![开关能量随电流通道时延校正的变化](../assets/switching.svg)

| 边沿 | 校正后的开通能量 | 校正后的关断能量 | 校正后功率 | 5 个时延点中的最大功率 |
| --- | ---: | ---: | ---: | ---: |
| 1.5 ns | 6 nJ | 6 nJ | 12 mW | 15.556 mW |
| 4 ns | 16 nJ | 16 nJ | 32 mW | 33.438 mW |

在这一组合成信号中，理想对齐后电压与电流同时作反向线性变化。令 u 为边沿内的归一化时间，瞬时功率为 12 × 2 × u(1−u) W，单沿能量为 12 × 2 × 边沿时长 / 6。不能把这个系数用于任意开关波形。慢边沿在中心点有 1 mW 裕量，残余校正量取 ±0.5 ns 时会超出 0.438 mW。快边沿在两个方向的时延误差下，单次开通和关断能量差异明显，不能分开取各自最大值再相加。

这里的电压与电流用于演示重叠损耗，未与 [RC 扫描](snubber-corners.md)中的电路联立求解。要评价同一块板的总损耗，应在对应驱动与吸收支路条件下重新采集这两路波形，并确认测量电流的支路边界。

## 换入自己的波形

- 在 cases 下逐项设置 file，相对配置文件解析。使用 UTF-8 逗号分隔数据，时间列 time_s 单位为秒，严格递增。电压和电流列默认 vds_v、id_a，可按文件指定 v_col 和 i_col。输入使用伏、安。每项可覆盖顶层的时延、开关频率、功率预算、采样间隔和窗口。
- turn_on_s、turn_off_s 分别给出电压时间轴上的固定起止秒数。两个窗口不得重叠，整体覆盖时长不超过一个周期。switch_khz 为重复频率，max_switching_mw 为两窗口净能量乘重复频率的预算。示例已省略两个窗口之间的平台数据，因此不可用于计算整周期导通损耗。
- current_lag_ns 表示电流通道相对电压的测量延迟。正值表示电流记录偏晚。工具按 I原始(t + current_lag_ns + residual_ns 中的某一项) 配对，公式中时延统一换算成秒。残余校正量始终包含 0。每个时延点对两个窗口施加同一个修正。worst 只比较列出的有效采样点，不对连续时延区间作保证。
- max_gap_ns 是窗口中任一路允许的最大原始采样间隔，包含边界插值用到的相邻采样点。根据最快边沿、带宽和测量精度设定。工具合并两路对齐后的时间节点，逐段对两条直线的乘积作二次多项式积分，按各自的过零点拆分正负面积，并检查内部极值。该算法在分段线性假设下精确，无法恢复仪器未捕获的尖峰。
- nominal 是中心校正结果。sweeps 中每项保留 applied_ns、turn_on、turn_off、switching_mw 和裕量。每个事件给出 net_nj、positive_nj、returned_nj、峰值功率及时间。两窗合计为负时，检查极性、测量偏置和储能变化，工具标为待确认。
- 校正后越出记录范围或遇到过大间隔时，保留原因并跳过该积分，不外推。所有点达标返回 0，有确定超限返回 1，输入错误返回 2，只有证据不足而无确定超限返回 3。若同时有超限和缺测，incomplete 仍为 true，核查缺测点后再判断。

## 从独立夹具估计探头时延

参考 [Tektronix 探头时延校正说明](https://www.tek.com/en/documents/technical-brief/effective-measurement-of-signals-in-silicon-carbide-%28sic%29-power-electronics-systems)，先调零并校准增益，接入接近纯电阻的夹具。保持测量线缆、探头量程、带宽、采样率和示波器通道补偿设置一致。用独立校准记录测量通道差。若示波器已经校正，只测剩余差值。

在本技能目录运行以下命令。第一个命令单独检查夹具，第二个命令读取校准配置并对开关波形积分。

```sh
python3 scripts/probe_delay.py assets/probe_delay.json
python3 scripts/switching.py assets/switching_calibrated.json
```

[夹具配置](../assets/probe_delay.json) 的每个 edges 条目为四个递增时间点 a、b、c、d，单位为秒。对[同步记录](../assets/probe_delay.csv)的各通道分别处理。

1. 在 [a,b]、[c,d] 中各取至少两个样本的中位数作为起止平台。选择已稳定的区段。确认幅度足以区分平台与噪声。
2. 在 [b,c] 中按起止平台差的 20%、50%、80% 分别线性插值。下降沿同样从起始平台算起。各阈值只允许一次穿越。两个通道允许反相，但各沿极性关系须一致。此处的三交点是工具的诊断方法。
3. 每对交点计算电流时间减电压时间，再扣除已知夹具固有延迟 fixture_lag_ns。正值表示电流通道滞后。至少覆盖一次电压上升和一次下降。各沿 50% 结果的中位数作为中心，所有交点与中心的差组成 residual_ns。
4. 用 max_residual_ns 限制最大绝对偏差。多次穿越、方向缺失、平台不足或间隔超过 max_gap_ns 时检查原始记录。若已知延迟跨度超过两倍限值，即使其余记录缺失也能确定超限。完整通过返回 0，超限返回 1，输入错误返回 2，仅证据不足返回 3。仅通过时给出可用的 current_lag_ns。

[校准积分示例](../assets/switching_calibrated.json) 的 calibration 相对开关配置文件解析，夹具 CSV 相对夹具配置解析。与手动 current_lag_ns 二选一。可追加 residual_ns 作为额外扫描点。校准不通过时，switching.py 保留校准结果并将对应功率标为待确认。校准中允许反相不代表自动翻转被测电流极性。

示例中两路合成斜坡分别持续 2 ns 和 3 ns，电流晚起步 0.2 ns。半幅差 0.7 ns，扣除夹具 0.1 ns 后得到 0.6 ns。两侧交点的残差为 ±0.3 ns。慢沿在这些点上的最大功率为 32.5265 mW。原示例额外扫描至 ±0.5 ns 后超限。交点残差只能表征这组边沿的形状差异，不能代替完整的时延不确定度或频率响应校正。

[ngspice 夹具网表](../assets/probe_delay.cir) 用匹配传输线给电流监测信号引入 0.7 ns 延迟。[回归测试](../test_probe_spice.py) 检查六个交点，扣除 0.1 ns 夹具延迟后得到 0.6 ns。交换通道并反转夹具修正的符号后应为 −0.6 ns。

## 叠加电压和电流零点偏移

[Tektronix 开关损耗测量指南](https://www.tek.com/en/documents/application-note/measuring-power-supply-switching-loss-oscilloscope) 说明了差分探头的直流偏移及电流探头剩磁和放大器偏移的影响。按设备说明完成调零和消磁，在同一量程、带宽和采集设置下记录测量前后的零输入读数。两次记录之间若再次调零，应重新划分测量批次。

```sh
python3 scripts/switching.py assets/switching_zero.json
```

在[开关配置](../assets/switching_zero.json)中为整批或各工况设置 zero。独立的[零输入 CSV](../assets/switching_zero.csv) 用 stage 区分 before 与 after，vds_v 和 id_a 分别为零输入时的读数，单位 V 和 A。每阶段至少 min_samples 行。不要用被测器件导通压降或关断漏电流当作探头零点。

- 中心修正值为两阶段中位数的平均值。drift 为后测中位数减前测中位数。各通道以两阶段所有样本的最小和最大值为边界，向外扩展非负余量 extra_v 和 extra_a。缺少规定样本时不计算该工况的功率。
- 每个时延点使用相同的一对零偏修正开通与关断窗口。设记录值为 V、I，零输入读数为 v₀、i₀。积分使用 (V−v₀)(I−i₀)，包含交叉项 v₀i₀。固定时延和窗口时，净能量对两项常量偏移分别为线性加常数，矩形范围内的极值可由四个角点求出。中心点另算，重复点合并。
- lowest 与 worst 给出扫描中的最小和最大净功率。该范围假设两个通道的零偏可独立取值，在两段积分窗内各自恒定。样本极值及外扩余量是工程假设，没有统计置信度。此方法不涵盖增益误差、快速漂移或离散时延点之间的极值。

示例的零偏范围为 ±13 mV、±8 mA。三种时延与五种零偏组合得到每工况 15 点。慢沿中心为 32 mW，仅扫描时延时上限为 32.5265 mW，叠加零偏后为 31.025664 至 33.504164 mW。33 mW 的示例预算在部分组合下超限。原始波形与零输入数据均为合成数据。
