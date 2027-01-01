---
name: ee-analog-precision
description: 设计或诊断精密模拟前端、ADC 双向阶梯扫描与迟滞、光电二极管跨阻放大器、TIA 反馈补偿与散粒噪声、SAR ADC 驱动、多通道切换与残余电荷、运放容性负载、双反馈补偿、分流电阻电流检测、PWM 共模恢复和 ADC 触发窗口、交流 PSRR、PSMR、供电杂散与边带、宽带噪声折叠与混叠、时钟相位噪声、孔径抖动、示波器时钟边沿、TIE、周期抖动、采样噪声、漂移、ADC 码密度、DNL、INL、缺码、相干单音 FFT、SNR、SINAD、THD、SFDR 和 ENOB。适用于分析读数随 PWM、通道切换或源阻抗变化的问题。
---

先画传感器、激励、回路、放大器、滤波、ADC、基准到数字码的链路。标出实际共模、差模极值、供电、温度、采样时间、MUX 顺序和输出带宽。缺失值保留符号，给出能缩小范围的测量。

1. 检查直流可行性。逐级检查输入共模和输出摆幅随负载的边界、偏置回路和过载恢复。分流测量按 [双向电流检测](references/current_sense.md) 运行 scripts/current_sense.py，核对 Kelvin 取样、自热、共模变化、双向摆幅与 ADC 误差。单独预算零点、增益、非线性和漂移，区分校准前后。
2. 按 [计算与实验](references/bench.md) 核算采样建立、稳定性与带内噪声。用同一输入参考面和带宽汇总。确定性最坏误差按方向或界限合并，独立随机项才用均方根合成。保留峰值与 RMS 区别。
3. PWM 电流检测按 [共模瞬态与采样窗口](references/pwm_sense.md) 运行 scripts/pwm_sense.py，检查参考电流、数据缺口与触发抖动，用 scripts/pwm_validate.py 锁定刻度并在独立记录中验证最差余量。固定刻度无法覆盖时，用 scripts/pwm_table.py 按已知的本周期指令脉宽分档，核对各档实测覆盖，用 scripts/pwm_trigger.py 检查双向跨档触发日志。有同步触发标记时用 scripts/pwm_aperture.py 逐次检查漏触发、重复触发及模拟余量。对读数跳动，固定采样配置，分别短接到合法共模、换低阻源、延长采集时间、调整采样相位、关停干扰源。每次只改一项。同步采集原始码、模拟输入、基准与局部地。检查探头自身是否改变结果。
4. 输出每项误差的输入等效值、码数、工况、证据与剩余预算。把相关性写成待验证假设。给出可以区分供电耦合、混叠与未充分建立的下一次实验。

光电流读出按 [跨阻补偿与噪声](references/tia.md) 运行 scripts/tia.py。用 diode_cases 配对同一偏压下的结电容、并联电阻和暗电流，核对反馈寄生和背景光电流，分别定位相位、峰值、带宽和噪声的最差工况。短光脉冲另用 pulse 检查采样和恢复窗口内的最大绝对误差，重复激励设置 period_ns 并对照首拍和周期稳态。启动时用 startup_cycles 逐拍检查，若 tail_confirmed 为假，增加拍数后再判断后续波形。退出码 3 表示后续误差未确认，选型排除此类方案。

评估容性负载时按 [跟随器隔离电阻](references/isolation.md) 运行脚本 scripts/isolation.py。标出反馈点，逐个负载比较相位裕量、两侧过冲、负载建立时间和静态误差。若隔离电阻压降超限，按 [双反馈补偿](references/dual_feedback.md) 运行 scripts/dual_feedback.py，扫描反馈电容，检查各交越、闭环极点和慢恢复。

分析同相驱动器时按 [带内噪声预算](references/noise.md) 运行 scripts/noise.py。核对两路电流噪声、反馈网络和源阻抗，分别报告 ADC 引脚噪声、主要方差来源及积分加密变化。

按 [边沿测量](references/edges.md) 运行 scripts/edges.py，核对阈值、沿方向和漏沿，再比较标称与拟合 TIE。保留频偏，区分周期标准差与相邻周期差绝对峰值。

分析时钟链路时按 [采样时钟抖动预算](references/jitter.md) 运行 scripts/jitter.py。核对相噪积分带宽、抖动参考面和实际模拟输入频率。对离散时钟杂散单独记录边带。

排查电源相关谱线时，按 [电源纹波与 ADC 杂散](references/psrr.md) 运行 scripts/psrr.py。区分直接耦合与调制边带，把相同折叠频率的确定性分量按相位合成。缺少相位时保留上下界。

比较采样率或抗混叠滤波时按 [采样后带内噪声](references/aliasing.md) 运行 scripts/aliasing.py，区分模拟谱上限、实际采样率和数字目标带，分别报告直接项与折叠项。

共用采样电容的多路 SAR 按 [通道切换与电荷恢复](references/mux.md) 运行 scripts/mux.py，用 --startup-scans 检查连续多轮与周期稳态，按实测初值复核预热轮数，比较丢首样和延长采集的误差、有效更新率。

对于单极点 SAR 采样链路，按 [预算脚本用例](references/bench.md#用脚本分配确定性误差预算) 运行 `python3 scripts/adc.py`，报告最短采集时间、确定性裕量和独立 RMS 噪声。

采集前按 [检出率规划](references/histogram.md#采集前按检出率规划重复次数) 用 scripts/staircase_plan.py 估算固定重复次数和采集时长，区分整轮置信度与单侧检出率。有预先固定的计划时，传 --plan 和 --setpoint-tolerance-v 核对实测电压及各阶重复次数。有激励与采样时间戳时用 --period-tolerance-s 检查首样等待和阶内周期。用 [ADC 引脚波形](references/histogram.md#复核采样前的引脚电压) 核对模拟建立，分开报告引脚越界与转换电压方向差。测静态线性度时，按 [码密度与端点拟合](references/histogram.md) 用 scripts/histogram.py 处理斜坡或正弦数据。明确直线定义、覆盖范围和最低样本要求。内部零命中码需要复测确认。保留原始码序，按 [双向阶梯扫描](references/histogram.md#双向阶梯扫描) 运行 scripts/staircase.py，分别检查反向变化、步长不足与转换电压方向差。确认各阶重复转换独立且稳定后，可用 --confidence 指定整轮置信度，报告最低重复次数与待复测区间。

需要测 ADC 动态指标时，按 [单音动态测试](references/fft.md) 用 scripts/fft.py 规划相干频率并分析连续原始码。注明输入幅度、频率、采样率、带宽和排除的谐波阶次。保留未归一化结果。
