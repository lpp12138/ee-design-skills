# 精密采样的四个判断

## SAR 建立

按 [TI SBAA256B](https://www.ti.com/lit/an/sbaa256b/sbaa256b.pdf) 获取采样开关、保持电容与外部 RC。最坏阶跃取前一通道与当前通道之差。采集窗口从开关闭合计至保持，不能直接用整个采样周期。单极点粗算 t ≥ RC ln(|ΔV|/允许残差)，仅在阶跃超过允许误差时使用。12 位、1 V 跨度、满幅阶跃、分配半 LSB 时为 122.07 µV，1 kΩ × 100 pF 需约 901 ns。可用 ee-sim-verify 的 settle.cir 复核。

实际多路系统按 [TI SLAA571A](https://www.ti.com/lit/an/slaa571a/slaa571a.pdf) 加入电荷再分配，模拟多个周期，比较首次和稳态采样。增大外部电容可缓冲回踢，也会延长源端恢复。扫开关电阻、有效电容、温度与最快切换。延长采集时间时维持相同采样率或记录频率改变造成的混叠差异。

## 运放

跟随器可先做 [隔离电阻扫描](isolation.md)。按 [TI SBOA626](https://www.ti.com/lit/wp/sboa626/sboa626.pdf) 核对反馈取样点、噪声增益、输出阻抗和总负载电容。比较加隔离电阻前后的环路增益、交越处相位裕量、小信号阶跃及大信号恢复。反馈在电阻前取样时特别核算负载电流造成的压降。过冲只能提示阻尼，不能唯一确定多极点环路相位裕量。

## 噪声

按 [ADI MT-047](https://www.analog.com/media/en/training-seminars/tutorials/mt-047.pdf) 将电阻热噪声功率谱 4kTR、放大器电压噪声谱和电流噪声谱乘各自到输出的传递函数模平方后积分，电流项用跨阻。白噪声经过单位增益一阶低通的等效带宽为 πfc/2。另计低频噪声与采样折叠。固定输入比较原始码直方图和 FFT，改变采样率观察尖峰是否按折叠关系移动。

## 电流检测

[ADI AN-105 图 96](https://www.analog.com/en/resources/app-notes/an-105fa.html) 提示检查 Kelvin 引线。假设 5 mΩ 分流器误纳入 0.2 mΩ 走线，比例误差为 4%，10 A 时额外计入 2 mV。对照器件端点和放大器引脚差压，分别做冷态与热稳态扫描。PWM 边沿同步偏差还应核对动态共模抑制和两侧滤波失配。

## 用脚本分配确定性误差预算

在 ee-analog-precision 目录运行，Python 3.9 以上，无第三方依赖。

```sh
python3 scripts/adc.py --bits 12 --span-v 1 --r-ohm 1000 --c-pf 100 --acq-ns 1000
python3 scripts/adc.py --bits 12 --span-v 1 --r-ohm 1000 --c-pf 100 --acq-ns 1000 --budget-lsb 0.5 --bound-uv 60 --bound-uv 20 --noise-uv 3 --noise-uv 4
```

第一例按满幅阶跃计算，所需约 901.09 ns，1 µs 后残余约 45.40 µV。第二例假设另有 60 µV 偏移和 20 µV 增益误差上界，半 LSB 总预算只剩 42.07 µV 可用于建立，超出约 3.33 µV。独立噪声合成为 5 µV RMS，单列且不参与确定性判定。

- span-v 为整个输入跨度，双极性 ±1 V 用 2 V。step-v 指定相邻通道电压差绝对值。r-ohm 和 c-pf 为单极点等效电阻、电容。acq-ns 只填有效采集时间。
- budget-lsb 默认为 0.5。每个 bound-uv 均以 ADC 输入端 µV 表示，最坏情况直接相加。按需要手动纳入量化等其他项。重复 noise-uv 仅用于同一带宽的独立 RMS 噪声。未提供噪声时输出 null。
- JSON 中 required_ns 为满足剩余预算的最短采集时间，null 表示延长窗口也无法满足。margin_uv 为正表示有剩余。退出码 0 表示模型内确定性项满足要求，1 表示超限，2 表示参数错误。未建模回踢、限流及多极点行为，需按上文复核。
