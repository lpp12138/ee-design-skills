# 从示波器波形提取开关节点振铃

## 先排除探测回路的影响

探头输入电容与地线电感也能产生振铃。记录探头型号、输入电容、带宽限制、采样率、接地点及输入和负载条件。对可共地的低压节点，用短接地弹簧在器件引脚旁复测。浮动测点用满足共模范围和带宽要求的差分探头。若只改变探测回路就显著改变频率，先复核探头负载和接法。参见 [Tektronix 电源转换器探测方法](https://www.tek.com/en/documents/application-note/probing-techniques-accurate-voltage-measurements-power-converters-oscillos)。

固定探头和工作点，分别记录未加电容与并入各个已知电容后的波形。每次取同一极性的开关沿，避开主切换斜坡及钳位区，窗口终点选在下一次开关动作前。保留可分辨的若干个周期。比较不同采样率和窗口的结果，检查削顶、混叠和底噪。若平均多次触发，先排除触发抖动使包络看起来衰减过快的情况。

## 从实测周期恢复固有频率

在驱动已进入平台、单个欠阻尼模式占主导时，以窗口起点为时间零点，节点电压可近似写成

```text
v(t) = V∞ + exp(−αt) [A cos(ωd t) + B sin(ωd t)]
ωd = 2π fd
ω₀ = √(ωd² + α²)
f₀ = ω₀ / (2π)
```

fd 是示波器上观察到的振铃频率，f₀ 是去除阻尼影响后的自然频率。α 用 s⁻¹ 表示，角频率用 rad/s，频率用 Hz。手算时选相隔 n 个周期的两个同极性峰，先扣除平台电压 V∞，记绝对偏差为 D₁、D₂，峰间隔为 Δt。则 fd ≈ n/Δt，α ≈ ln(D₁/D₂)/Δt。后一个峰已接近噪声时，改用更早的峰复核。

对于驱动端串联 R、L，节点对地接 C 的模型，ω₀² = 1/(LC)，α = R/(2L)。并联 RLC 的衰减关系不同。参见 [Clemson 串联 RLC 实验式 9.2–9.5](https://www.clemson.edu/cecas/departments/ece/document_resource/undergrad/lab_manuals/ece_211.pdf#page=51) 和 [MIT 二阶电路讲义](https://circuits.mit.edu/_static/S23/final_review/final_exam_review_pt2.pdf#page=1)。

## 复核回路参数

对每次测量分别求 ω₀。若加入已知电容 Cₐ 时 L 保持不变，则 1/ω₀² = L(Cₚ + Cₐ)。用斜率求 L、截距除以斜率求含探头的 Cₚ，再按 [RC 吸收支路指南](snubber.md) 处理探头电容。用 R = 2Lα 估算各次的等效串联损耗，不能直接把这个 R 当作外加吸收电阻。

在同一串联模型下，仅改变电容时 α 应近似不变。若 α 随附加电容显著变化、残差仍有周期性、出现拍频或不同窗口给出矛盾结果，应核查附加器件寄生、结电容随电压的变化和多模耦合。复测前保留每组原始波形与拟合结果，不宜用一个平均值掩盖差异。

## 从 CSV 直接选 RC

从仓库根目录运行。需要 uv、ngspice。第一条命令读取[示例配置](../assets/ringing.json)和[示例 CSV](../assets/ringing.csv)，完成波形拟合、参数提取与吸收支路筛选。第二条命令重放导出的候选网表。

```sh
uv run ee-power-emi/scripts/ringing.py ee-power-emi/assets/ringing.json --export reports/from-scope.cir
ngspice -n -b reports/from-scope.cir
```

![三组模拟开关节点波形，浅色背景为 5 至 105 ns 拟合窗口](../assets/ringing.svg)

波形源为[三组独立的串联 RLC 网表](../assets/ringing.cir)。运行该网表会在当前目录写出 ringing.dat，四列依次是时间、基线电压、额外并联 100 pF 和 300 pF 后的电压。CSV 是这份仿真的带列名版本。三组均包含 10 pF 探头负载。

| 额外并联 | 振铃频率 fd | 修正后 f₀ | 窗口内周期数 |
| ---: | ---: | ---: | ---: |
| 0 pF | 99.950 MHz | 99.999 MHz | 9.99 |
| 100 pF | 70.641 MHz | 70.711 MHz | 7.06 |
| 300 pF | 49.901 MHz | 50.000 MHz | 4.99 |

从这三组采样估得 L = 25.33 nH，扣除探头后的节点电容约 90.003 pF，回路串联损耗约 1.000 Ω。原网表中这三项分别为 25.33 nH、90 pF、1 Ω。再按 [RC 吸收支路模型](snubber.md) 扫描 12 组候选，2 组达标，其中 12 Ω、330 pF 的电阻功耗较低，约 52 mW。该案例用于校验参数恢复与选型流程，真实探头、器件和布线还需用台架复测。

### 换成自己的数据

1. 把示波器数据整理成 UTF-8 逗号分隔文件。首行包含 time_s 和电压列名，时间单位秒、电压单位伏，时间严格递增。可在同一 CSV 放多条共用时间轴的波形，也可以每次测量独立保存。触发点以前可使用负时间。
2. 每项 measurements 的 file 相对配置文件解析，column 默认 voltage_v。added_pf 是额外并联电容的有效值，至少包含零和一个正值。start_s 与 end_s 按各文件时间轴指定闭区间。用实际平台段取窗，不必从同一相位开始。
3. 配置 probe_pf、max_fit_percent 和吸收网络候选、驱动与预算，含义见[测频法](snubber.md)。此入口根据各组 α 的中位数乘 2L 推算 loop_ohm。若已独立测得回路损耗，需要指定该值，可改用 snubber.py 并将每组修正后的 ring_mhz 填入配置。
4. 确认拟合的 offset_v 与示波器平台相符，initial_amplitude_v 是拟合包络在窗口起点的幅度。对照不同窗口的 damped_mhz、alpha_per_s 和 residual_percent。拟合器只在初始化频率时将波形插值到均匀网格做 FFT，随后在原采样时刻最小二乘拟合平台、两项正交振幅、衰减率和振铃频率。

### 哪些情况需要补测

- 窗口至少取 24 个采样点。少于 3 个拟合周期、最大相邻采样间隔超过振铃周期的 1/8，或 α 乘窗口时长低于 0.1 时，工具保留结果并标为待确认。采样间隔检查无法排除已折叠到低频的混叠。
- residual_percent 为拟合残差 RMS 除以去均值电压 RMS 的百分数。示例 max_residual_percent 为 3。decay_spread_percent 为各组 α 的极差除以中位数的百分数，示例 max_decay_spread_percent 为 10。这些是工程筛选假设，不代表测量置信度。
- 拟合未收敛、残差或衰减率差异超限、频移关系不符时，检查 reasons 和 captures。此时返回 3，evaluated 为 0，未生成新网表。已有同名网表仍属于上一次运行。输入列、时间范围或求解出错时返回 2。进入 ngspice 后，至少一组达标返回 0，全部确认超限返回 1，只有待确认或待确认与超限并存时返回 3。
