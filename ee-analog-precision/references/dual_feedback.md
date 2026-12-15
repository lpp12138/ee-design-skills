# 容性负载跟随器的双反馈补偿

当[单个隔离电阻](isolation.md)能抑制振铃，但负载电流在电阻上的压降已超过直流误差预算时，可尝试双反馈。先确认运放采用电压反馈且允许单位增益工作。电流反馈型运放的补偿要求不同，见 [ADI 应用问答 25](https://www.analog.com/en/resources/analog-dialogue/articles/ask-the-applications-engineer-25.html)。

## 低频校正负载电压，高频取样输出引脚

同相端接输入，输出引脚 VO 经 Riso 接负载节点 VL，RL 与 CL 从 VL 并联到地。将 Rf 从 VL 接到反相端，将 Cf 从 VO 接到反相端。接线可对照 [TI SBOA626 图 4-14](https://www.ti.com/lit/wp/sboa626/sboa626.pdf#page=42) 和 [ADI 环内补偿示意图](https://www.analog.com/en/resources/analog-dialogue/articles/techniques-to-avoid-instability-capacitive-loading.html)。

忽略输入电流和输入电容时，对反相端列节点方程可得

```text
V− = (VL + s Rf Cf VO) / (1 + s Rf Cf)
```

- 直流下 Cf 开路，反相端跟随 VL。若负载电流向外流出，VO 需要比 VL 高约 Iload × Riso。检查输出摆幅、驱动电流和输入偏置电流经 Rf 产生的误差。
- 高频下反相端趋近 VO，减轻负载充放电延迟对反馈的影响。Rf 与 Cf 串联后跨接在 Riso 两端，精算时保留这条电流路径。
- 在 1/(2π Rf Cf) 处，两条取样路径的导纳幅值相同。环路交越频率还取决于运放开环响应及实际负载。按 TI 的设计起点，可先选择 Rf ≥ 100 × Riso，减小高频旁路对隔离效果的影响，再扫描 Cf。增大 Rf Cf 可能延长最后一段恢复时间，参见 [TI 双反馈瞬态比较](https://www.ti.com/document-viewer/lit/html/SSZT999)。

## 实板复核

1. 将 Cf 靠近输出引脚和反相端放置，Rf 从真正需要稳压的负载点取样。固定探头、负载和工作偏置，先记录单电阻方案的 VO 与 VL，再接入双反馈作对照。
2. 在相同输入下改变直流负载，测量 VO − VL 与 VL − Vin。若压降随电流增大而负载电压仍贴近目标，说明低频反馈在补偿压降。另查最大负载时 VO 到电源轨的余量。
3. 分别施加小幅输入阶跃和固定输入下的负载电流阶跃。记录两节点过冲、振铃以及 VL 最后进入误差带并保持的时刻。再放大观察长尾，标明误差带中心、采样期限和记录总时长。两种激励可能给出不同的恢复时间，见 [TI SBOA626 第 54 页](https://www.ti.com/lit/wp/sboa626/sboa626.pdf#page=54)。
4. 改变负载电容、负载电流与反馈元件容差，复核最差组合。若初始响应平稳却在采样时刻仍有残差，先检查补偿时间常数和静态误差，再决定是否调整 Cf。

## 扫描反馈电容

安装 uv 和 ngspice，在仓库根目录运行。第一条命令按已装的 10 pF 判定，预期退出 1。第二条命令检查独立交流网表、稳定和不稳定情形以及瞬态步长的影响。

```sh
uv run ee-analog-precision/scripts/dual_feedback.py ee-analog-precision/assets/dual_feedback.json
python3 -m unittest discover -s ee-analog-precision -p test_dual_feedback.py
```

[算例](../assets/dual_feedback.json) 使用与[单电阻示例](isolation.md)一致的合成双极点运放，Riso 为 47 Ω，Rf 为 10 kΩ。RL 为 10 kΩ，CL 依次取 470 pF、1 nF 和 1.5 nF。只取样 VO 时直流误差约 0.469%，双反馈减至 0.00101%。本例规定直流误差上限 0.01%，允许更长的建立时间。两个示例的判定条件不同。

| Cf | 最小相位裕量 | 最大 VL 过冲 | 最长建立时间 | 限制因素 |
| ---: | ---: | ---: | ---: | --- |
| 4.7 pF | 59.33° | 47.40% | 1.751 µs | 过冲 |
| 10 pF | 66.13° | 33.49% | 1.344 µs | 过冲 |
| 22 pF | 63.98° | 20.30% | 1.072 µs | 过冲 |
| 33 pF | 63.12° | 14.99% | 1.544 µs | 过冲 |
| 47 pF | 62.57° | 11.25% | 2.200 µs | 过冲 |
| 68 pF | 62.16° | 8.32% | 3.040 µs | 满足所列工况 |
| 100 pF | 61.86° | 7.46% | 4.149 µs | 建立时间 |

![三种反馈电容的负载阶跃响应与建立尾段](../assets/dual_feedback.svg)

左图横线标出 10% 过冲上限。右图放大 2 至 5 µs 的恢复过程，横线标出终值的 100.1%，竖线标出 3.5 µs 期限。100 pF 的曲线在期限后才进入误差带。

输入在 2 ns 内从 0 升到 10 mV。从斜坡起点计时，要求 VL 在 3.5 µs 内进入其终值 ±0.1% 且保持至 5.3 µs。过冲上限为 10%，相位裕量下限为 50°。表中各列独立取最差值。以 10 pF 为例，最小相位裕量发生在 470 pF，最大过冲发生在 1.5 nF。还要查看各工况的 pin_overshoot_pct，确认 VO 摆幅足以实现线性模型预测的波形。

- 用 iso_ohm 和 rf_ohm 指定两个电阻。installed_cf_pf 与 candidates_cf_pf 合并去重，逐一检查 loads_pf 中的所有电容。通过全部要求的方案按最长建立时间从短到长选择，平局取较小的 Cf。没有合格方案时 recommended 为空。
- 最慢工况在观察窗内仍未建立时，worst_settle_ns 为空。任何闭环极点实部非负时，跳过该工况的瞬态并标为不稳定。退出码 0 表示已装值通过，1 表示已装值超限，2 表示配置或计算错误。
- 这些结果只覆盖离散的标称值。用实际容差、偏置、温度和负载重复扫描，缩小 step_ns 并延长 hold_ns 复核临界点。模型未含输入电容、输入偏置电流、压摆率、输出限流和频变输出阻抗。大幅度阶跃需另做验证。

## 复算环路

令 A(s) 为隔离电阻示例中的双极点开环增益，Ro 为开环输出电阻，R 为 Riso。将 Rf 和 Cf 的串联支路与 R 并联，对 VO 和 VL 写节点方程，得到下式。

```text
Y = 1/RL + s CL
P = 1 + s Rf Cf
Q = 1 + s (R + Rf) Cf
D = (1 + Ro Y) Q + R P Y
N = Q + R (s Rf Cf) Y
T = A N / D
VL / Vin = A Q / (D + A N)
```

脚本将频率按增益带宽积归一化，令环路分子与分母的模平方相等，求频率平方的全部正实根。crossings 列出各交越频率与相位裕量。另将 D + A N 通分求闭环极点，用最大实部检查线性稳定性。

[独立交流网表](../assets/dual_feedback.cir) 用跨导源和 RC 级模拟运放，从反相端读回返回信号。将 Riso、CL、Cf 分别改为 500 Ω、5 nF、2 pF 时，环路在约 0.520、2.531、3.398 MHz 三次穿越 0 dB。此时应同时检查闭环极点和实际响应，单独引用最高频交越处的裕量会漏掉低频的 10.97°。
