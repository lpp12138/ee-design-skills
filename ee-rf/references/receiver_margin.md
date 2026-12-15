# 从串扰波形核对接收器噪声裕量

## 把输入电容放在正确的参考面

先在[四端口模型](edge.md)里确认接收器位于近端还是远端。将引脚输入电容并到对应端口，已包含在模型中的封装和焊盘寄生只计一次。频率越高，容抗越小，端接反射的幅度和相位都可能改变。分别计算裸板与接探头两种情况，比较尖峰及其到达时间。[Tektronix 图 5.4](https://download.tek.com/document/02_ABCs-of-Probes-Primer.pdf#page=35) 展示了探头电容如何延长测得的上升时间。

## 分开核对静态高低电平

让受扰线分别保持低、高电平，记录接收引脚相对本地地的基线。把有符号的串扰电压叠加到对应基线，得到 V低(t) 和 V高(t)。在同一观察窗口内计算两种裕量。

- 低电平裕量 = VIL(max) − max V低(t)
- 高电平裕量 = min V高(t) − VIH(min)

按 [TI SN74LVC1G74 手册第 6.3 节](https://www.ti.com/lit/ds/symlink/sn74lvc1g74.pdf#page=6)，供电 3.0 至 3.6 V 时，两条保证边界分别为 0.8 V 和 2.0 V。负裕量表示越出保证范围，实际是否误采还取决于时序。

对[同步数据输入](https://www.ti.com/product/SN74LVC1G74)，从最早有效采样沿向前扣除建立时间，到最晚采样沿向后加上保持时间，检查整个窗口。窗口跨周期时合并前后两段。时钟和异步控制线还需检查全周期的额外边沿和脉宽。

## 用同一四端口网络比较接探头前后

从仓库根目录运行。沿用[偶模与奇模示例](edge.md)，将远端设为 10 kΩ 并联 3 pF，比较接入 5 pF 探头后的总负载 8 pF。下列 300 mV 与 800 mV 门限为演示假设，与上面的 TI 器件规格无关。静态高、低电平刻意各留 10 mV，便于观察越界。

```sh
mkdir -p reports
python3 ee-rf/scripts/modal_line.py --even 55 80 --odd 45 76 \
  --stop-hz 50e9 --steps 200 > reports/wide.s4p
for pf in 3 8; do
  uv run ee-rf/scripts/edge.py reports/wide.s4p \
    --ports 1 2 3 4 --ohm 35 75 35 10000 --pf 1 3 1 "$pf" \
    --volts 2 --rise-ps 800 --fundamental-hz 250e6 \
    --max-mv 50 --max-delta-mv 2 --receiver far \
    --levels-mv 290 300 800 810 --window-ps 100 1200 \
    --csv "reports/pin-$pf.csv" > "reports/pin-$pf.json"
done
```

第一次退出码为 1，第二次为 0。若使用遇错即退出的命令行环境，请分开执行。CSV 中的 far_mv 是相对基线的偏移，画高电平波形时加 810 mV。

![远端静态高电平在裸接收端越过 800 mV 下限，接入 5 pF 探头后没有越界](../assets/receiver_margin.svg)

| 远端总电容 | 窗口内低电平裕量 | 窗口内高电平裕量 | 高电平低于 VIH 的累计时间 |
|---|---:|---:|---:|
| 3 pF | −0.66 mV | −4.95 mV | 211.1 ps |
| 8 pF | +5.39 mV | +0.91 mV | 0 ps |

示例中，接探头改变了端接反射，降低了负向噪声峰值。0.91 mV 只代表给定模型的计算余量。实测需计入探头与接地附件的频率响应、仪器误差和基线漂移，必要时换低电容探头并对比。直接增加板端电容还会影响受扰线自身翻转时的建立时间。

## 参数与判读

- --pf 和 --ohm 均按驱动、直通、受扰近端、受扰远端排列。电容以 pF 指定，默认全零。端口对地导纳为 Y = 1/R + jωC，反射系数为 (1 − Z₀Y)/(1 + Z₀Y)。驱动端用开路激励除以源电阻得到诺顿电流，各频点同时求四个端口的反射。
- --receiver 选 near 或 far。--levels-mv 的顺序为静态低、VIL(max)、VIH(min)、静态高。两种状态使用同一小信号端接。若高低状态输出阻抗不同，按各状态参数分别运行并读取对应裕量。模型未包含钳位导通和非线性输出阻抗。
- --window-ps 默认检查整个周期。以干扰信号上升起点为 0，4 ns 周期内的 3900 100 表示从 3900 ps 到下一周期的 100 ps。报告将 stop_ps 展开到 4100 ps，最差时刻按周期取模。边界点直接计算傅里叶级数，内部在时域网格找极值，穿越时刻线性插值。核对 step_ps 是否足够细。
- receiver.margin_mv 取两种静态裕量的较小值。顶层 margin_mv 仍然对应近、远两端全周期绝对峰值与 --max-mv 的差额。任一判据超限返回 1。半带宽和全带宽的波形差超过 --max-delta-mv 时标记 incomplete，未见超限时返回 3。
- [整板计划](../../ee-sim-verify/assets/project.json) 的 RF-12 用仓库自带的 5 GHz 文件，原端接高电平裕量约 −4.76 mV。与上面的 50 GHz 结果比较，峰值与越界时长均随带宽变化。两种结果都是合成网络计算。

[独立 ngspice 网表](../assets/receiver_margin.cir) 用受控源连接物理端口和两条模态传输线，在物理端口接入不对称 RC 负载。运行 `python3 -m unittest discover -s ee-rf -p test_edge.py`，核对第五个周期的四端电压及窗口内两种裕量。每个端口对照的波形 RMS 误差要求小于 0.05 mV。

当受扰线也翻转时，按[动态串扰](xtiming.md)扫描两线相位，比较接收端过阈偏移与时间预算。
