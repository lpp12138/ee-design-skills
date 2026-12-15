# 输入滤波器的差模插入损耗

## 先沿噪声传播方向标出端口

画出变换器、本地输入电容、待评估滤波器、线束和线路阻抗稳定网络（LISN）。按 [ADI 差模滤波教程图 1、图 3](https://www.analog.com/en/resources/analog-dialogue/articles/2020/03/23/15/02/speed-up-the-design-of-emi-filters-for-switch-mode-power-supplies.html)，输入脉动电流产生的差模噪声从变换器一侧向 LISN 传播，方向与直流供电相反。先用[双通道测量](modes.md)确认目标频点由差模主导。若共模也显著，单独降低差模后，每线总电压还会受两者相位关系影响。

- **噪声源侧**　标出变换器端的等效噪声源和复阻抗。若端口实测阻抗已包括本地输入电容，模型里只计一次。比较有无滤波器时保留变换器正常工作所需的本地电容。
- **接收侧**　从滤波器向外看，负载包括参考面以外的线束、LISN 和已端接的测量链。接收机同轴输入标称 50 Ω，板端看到的差模阻抗仍与频率和接线有关。若两根线分别通过相同阻抗 Z 接到理想公共参考点，纯差模电流经过的回路阻抗为 2Z。核对采用的是每线半电路还是完整线间模型，避免重复折算。
- **观察量**　保持观察点、端接和电压定义一致。每线差模电压为 (V₁ − V₂)/2，线间电压为 V₁ − V₂。两种定义在同口径的插入损耗比值中相消，换算绝对 dBµV 时相差约 6.02 dB。

## 50 Ω 曲线怎样用

按 [Murata 插入损耗说明](https://www.murata.com/en-eu/products/emc/emifil/library/knowhow/basic/s2-chapter01-p1) 核对数据手册两端的测试阻抗。以相同激励和端接下接收侧的电压为准，令 V₀ 为直通基线，V₁ 为装入滤波器后的读数。

```text
IL(f) = 20 log₁₀ |V₀(f) / V₁(f)|
```

正值表示衰减，负值表示该频点电压上升。两端均匹配 50 Ω 且基线为理想直通时，IL 等于 −20 log₁₀ |S₂₁|。换成板上的复阻抗后，应重新求两次接收电压。对有方向性的拓扑，保留实际装配方向。即使网络互易，两端阻抗不同时互换滤波器两端也可能改变结果。

## 从寄生参数回到实板

按 [ADI 图 4 及差模滤波器分析](https://www.analog.com/en/resources/analog-dialogue/articles/2020/03/23/15/02/speed-up-the-design-of-emi-filters-for-switch-mode-power-supplies.html) 检查低频谐振峰和高频衰减回落。电容采用工作偏压下的有效容值，计入 ESR、ESL 与回路电感。电感核对负载电流下的感值、绕组电阻和并联寄生电容。加密扫描开关基波、谐波、谐振点和负插损区间。布局上分开滤波器两侧走线，检查跨接寄生和共用回流是否绕过滤波支路。

复测时固定输入、负载、工作模式、线束、接地、LISN 端接、检波器和分辨率带宽。逐频比较直通和装入后的读数，记录底噪。若装入后低于可分辨电平，只能给出衰减下界。若开关频率或脉冲模式改变，重新确认噪声源与模型假设。另用[变换器输入阻抗与滤波器输出阻抗](interaction.md)核查稳定性，必要时[比较阻尼方案](damping.md)。插入损耗衡量相对变化，绝对发射仍需按对应测量条件[校准预扫并复测](prescan.md)。

## 复现一次负插损

从仓库根目录分别运行下列命令。两条命令都预期返回 1，第一条仍会写出第二条所需的阻抗表。

```sh
python3 ee-power-emi/scripts/insertion.py ee-power-emi/assets/insertion.json \
  --export reports/dm.csv --impedance reports/dm-z.csv
python3 ee-power-emi/scripts/interaction.py reports/dm-z.csv \
  --min-separation-db 6 --min-distance 0.5
```

[配置](../assets/insertion.json) 中的 trace 相对配置文件解析。[合成扫频](../assets/insertion.csv) 从 100 kHz 到 100 MHz，共 301 点。示例把 5 Ω 与本地电容支路（470 nF、30 mΩ、1 nH 串联）并联作为变换器输入阻抗，用 100 Ω 并联 10 µH 演示差模负载。实际使用时请替换为同一工况下的端口数据。可对照 [TI 输入滤波器设计图 4a](https://www.ti.com/lit/eb/slyy208/slyy208.pdf#page=14) 核对差模等效电路。

| CSV 列 | 输入要求 |
|---|---|
| hz | 严格递增的正频率，各列同频对齐 |
| zin_re、zin_im | 朝变换器看入的阻抗实部和虚部，Ω |
| lisn_re、lisn_im | 朝线束和 LISN 看入的阻抗实部和虚部，Ω |
| baseline_dbuv、limit_dbuv | 直通读数和同口径目标，dBµV。限值可留空 |

从变换器向外依次为并联导纳 Y₁、串联阻抗 Z、并联导纳 Y₂。两端分别累加 converter_side 和 lisn_side 中各串联 RLC 支路的导纳，空列表表示开路。Z 为电感及绕组电阻串联后再并联绕组电容。用以下关系复算任意一行，Zs 对应 zin，ZL 对应 lisn。

```text
A = 1 + Z Y₂                B = Z
C = Y₁ + Y₂ + Y₁ Z Y₂       D = 1 + Z Y₁
V₁/V₀ = (Zs + ZL) / [A ZL + B + Zs (C ZL + D)]
滤后电平 = 直通读数 − IL
剩余裕量 = 目标 − reserve_db − 滤后电平
```

![插损局部图，π 型在 513 kHz 附近由 50 Ω 测试时的衰减转为复阻抗端接下的放大](../assets/insertion.svg)

以 55 dBµV 合成目标、3 dB 预留为例，按各自最小裕量排序如下。

| 方案 | 最差频点 | 滤后电平 | 剩余裕量 |
|---|---:|---:|---:|
| π 型，已装 | 512.86 kHz | 80.05 dBµV | −28.05 dB |
| 去掉 LISN 侧的 100 nF | 501.19 kHz | 61.92 dBµV | −9.92 dB |
| π 型在 LISN 侧另加 1 µF 阻尼支路，总串联电阻 470 mΩ、总电感 3 nH | 501.19 kHz | 48.13 dBµV | +3.87 dB |

在 512.86 kHz，π 型的 50 Ω 插损为 +24.23 dB，换成示例复阻抗后为 −3.92 dB，直通的 76.13 dBµV 升至 80.05 dBµV。最大放大发生在 537.03 kHz（8.95 dB），该点直通噪声较低，所以最小插损 minimum_loss 与最差裕量 worst 出现在不同频点。

installed 决定退出码。已知超限返回 1，全部已评级且满足返回 0，仅有缺失限值而没有已知超限时返回 2 并列出 unrated_hz。输入错误也返回 2，诊断写到标准错误。限值不完整时不推荐方案。recommended 仅在全部频点满足噪声目标的候选中选最小裕量最大的方案。

第二条命令用导出的 (A ZL + B)/(C ZL + D) 复查源侧阻抗。即使阻尼方案通过噪声筛选，仍有 129 点未满足示例 6 dB 阻抗间隔，阻抗比到 −1 的最小距离约 0.977。应复核约 5.25 MHz 以上的器件模型及端口测量，再结合环路响应判断稳定性。单项间隔不足不能证明振荡。

[独立 ngspice 网表](../assets/insertion.cir) 用电流源和实际支路逐频对照三组复电压比、π 型匹配插损及阻尼方案输出阻抗。运行 `python3 -m unittest discover -s ee-power-emi -p test_insertion.py` 可复核。模型假设窄带激励与端接在改装前后不变，只计算给定频点。宽带检波、模式转换、寄生旁路和真实合规裕量需另行验证。
