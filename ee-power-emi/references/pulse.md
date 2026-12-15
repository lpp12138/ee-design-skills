# 从 PDN 阻抗峰到负载阶跃

## 同一个测点，两种检查

在负载电源脚与本地回流脚之间定义测量端口。先从允许的电源偏差中扣除稳压误差、直流压降和其他已分配项，用剩余动态预算除以负载变化量，得到初筛用的目标阻抗。例如 50 mV 与 0.1 A 对应 0.5 Ω。用 [PDN 扫频](design.md) 找出峰值频率，加密附近扫频，核对偏压下的有效电容、ESR、ESL 及安装路径。[Cadence 的 PDN 阻抗教程](https://resources.system-analysis.cadence.com/power-integrity/2020-managing-impedance-in-your-pdn-e2e-k) 介绍了如何把过孔、平面和去耦支路纳入模型。

在线性小信号模型中，负载吸收的增量电流在端口上产生 `ΔV(f) = −Z(f)·ΔI(f)`。时域峰值取决于各频率的幅度和相位。将阻抗峰乘以电流阶跃量无法直接得到最大跌落。保持阶跃幅度不变，分别改变边沿和脉宽，观察加负载时的跌落、卸载时的过冲及后续振铃。若某个脉冲没有激发已知阻抗峰，仍应保留扫频风险项。

## 台架复核

1. 记录板版次、输入电压、温度、工作模式、起止电流及脉宽。同步采集负载电流和端口电压，直流耦合保留绝对电平。用短回流探测，记录带宽、采样间隔、探头和通道时延。用电流边沿触发并保留阶跃前的稳定段。
2. 把动态负载尽量靠近测点。按实测电流计算上升和下降时间，注明是 10%–90% 还是完整线性斜坡。后者在理想线性条件下为前者的 1.25 倍。夹具和引线电感会限制电流变化率，详见 [Analog Devices 负载瞬态测试指南](https://www.analog.com/en/resources/technical-articles/line-and-load-transient-testing-for-power-supplies.html)。
3. 对齐实测和仿真的电流边沿，分别报告相对阶跃前基线的变化和相对供电规格上下限的裕量。对加载、卸载分窗，用 [电源时域分析](rail.md) 复核各自的建立时间，保证窗口覆盖所需保持期。若振铃频率接近阻抗峰，单独改变一个去耦支路或夹具长度后复测，核对频率和幅度是否随之变化。
4. 用更小的仿真时间步长重复计算并比较极值。集中 RLC 网络只覆盖给定支路和激励。若恢复过程受稳压器环路、限流、轻载模式切换或共享供电路径主导，补充相应模型并在对应工况下实测。

## 复跑半余弦负载脉冲

在 ee-power-emi 目录运行。先用 pdn.py 扫频，示例因降容工况超限而返回 1。后两条命令预期返回 0。

```sh
python3 scripts/pdn.py assets/pdn.csv --droop-mv 50 --step-a 0.1 --ppd 200
python3 scripts/pulse.py assets/pdn.csv --rail-v 3.3 --step-a 0.1 \
  --rise-ns 10 --hold-us 1 --fall-ns 10 --observe-us 2 \
  --droop-mv 50 --overshoot-mv 50 --max-step-ns 1 --export-dir traces
python3 scripts/rail.py traces/pulse-2.csv --target-v 3.3 --max-pkpk-mv 100
```

每个工况以零增量稳态起算，电流从零按半余弦上升到 step-a，维持 hold-us 后按半余弦下降到零，继续观察 observe-us。rise-ns 和 fall-ns 是完整边沿时间 T。上升时电流为 ΔI × (1 − cos(πt/T)) / 2，10%–90% 用时约 0.5903 T。输入示波器读数前先换算。rail-v 是电压 CSV 的基线，不会自动改变 CSV 中的偏压电容。电阻和电感按并联数量等比分摊，电容按数量相加。每个工况至少有一条 c_uf 留空的直流供电路径。

| 工况 | 阻抗峰 | 全窗跌落 | 全窗过冲 |
| --- | ---: | ---: | ---: |
| nominal | 约 0.487 Ω | 7.77 mV | 6.77 mV |
| biased | 约 0.799 Ω | 9.75 mV | 8.78 mV |

- 全窗极值 以阶跃前基线为准。droop_at_s 和 overshoot_at_s 标出最差时刻，loading 与 unloading 按卸载开始时刻 release_s 分窗。margin_mv 取两个全窗预算的较小剩余量。rail.py 的峰峰值复核检查波形跨度，正负预算仍应各自判定。
- 程序按 [ngspice 瞬态分析的最大步长设置](https://ngspice.sourceforge.io/docs/ngspice-43-manual.pdf#page=309) 执行两遍。粗步长取指定上限与四段时长各自的 1/20 中最小值，细步长再减半。peak_change_mv 取两次跌落和过冲差值绝对值的较大者。超过 --tolerance-mv（默认 0.01 mV）或两次判定不一致时标为 unconfirmed，进一步减小步长并检查观察窗。数值稳定不能验证模型假设。
- 可选 --export-dir 按工况首次出现顺序导出细步长网表和 CSV，编号从 1 开始，重复运行会替换同名文件。export_prefix 给出工况对应的前缀。CSV 含 time_s、voltage_v 和 delta_current_a，电流以负载吸收为正。单独重跑 .cir 时，trace.dat 保存时间、相对基线的电压增量和负载电流，电压单位为 V。
- 返回 0 表示全部工况符合本次激励的预算，1 表示有已确认超限，2 表示输入或执行错误，3 表示缺少供电路径或数值证据不足且没有已确认超限。多个工况并存时同时检查 incomplete。单个脉冲不覆盖连续周期激励、谐振累积或更快边沿。
