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
