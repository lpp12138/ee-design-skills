# 发射信道功率、邻道泄漏与占用带宽

## 先核对频谱仪导出量

1. 记录发射模式、调制、功率档、占空比、触发门控、参考面、衰减和校准状态。比较两次测量时固定积分频段、检波器、窗函数和平均方式。检查过载指示，改变输入衰减复测，确认邻道读数未被仪器自身失真或噪底主导。
2. 按 [Keysight 信道功率说明](https://www.keysight.com/bz/en/assets/9018-05631/user-manuals/9018-05631.pdf#page=114) 区分通道内总功率与归一到 1 Hz 的功率密度。使用功率域平均的数据。CSV 每行用 lo_hz、hi_hz 明确一个频格的两个边界，按频率升序排列，可不等宽，不能重叠。行内只允许以下两种电平列之一。

| 列名 | 输入定义 | 换算成 mW/Hz |
| --- | --- | --- |
| psd_dbm_hz | 该格平均功率谱密度，dBm/Hz | 10 的（读数 ÷ 10）次方 |
| power_dbm | 非重叠频格内的积分总功率，dBm | 先换算成 mW，再除以整个频格宽度 |

普通扫频仪显示的 dBm 点值可能来自重叠的分辨率滤波器。不要把它直接当作独立频格功率，也不能默认频率步长等于等效噪声带宽。只有中心频率和原始读数时，先根据仪器说明取得已归一的功率密度和有效边界，或使用仪器的信道功率功能。EMI 峰值、准峰值 dBµV 和 VNA S 参数也不适用于此输入。

## 定义积分区域

- [配置样例](../assets/spectrum.json) 的 span_hz 是占用带宽计算范围，main_hz 是主信道范围。可用 adjacent_hz 指定任意命名的邻道，省略时只计算主信道和占用带宽。所有信道均用 Hz 边界，必须位于 span_hz 内，允许共用端点。max_bin_hz 限制原始频格宽度，切割后仍按原宽检查。
- 每个频格内假设密度均匀，取与目标信道相交部分的宽度乘密度，按 mW 求和后换回 dBm。窄峰恰好跨边界时需加密频格复核。ACLR 取主信道功率减邻道功率，单位 dB，越大越好。relative_dbc 采用相反方向。比较前核对厂家显示约定及信道滤波方式，参见 [Rohde & Schwarz 邻道泄漏说明](https://www.rohde-schwarz.com/us/products/test-and-measurement/analyzers/signal-and-spectrum-analyzers/understanding-adjacent-channel-leakage-ratio-aclr_258371.html)。本工具只实现矩形积分，不实现特定制式的加权滤波。
- 按 [Keysight 占用带宽说明](https://www.keysight.com/tn/en/assets/9018-04190/user-manuals/9018-04190.pdf#page=224) 对 span_hz 内的功率从两端累积。occupied_percent 默认 99，每端去掉总功率的 0.5%，在边界格内按功率比例求位置。输出上下边界及其差值。扩大跨度和减小频格各复测一次，检查截断和带外底噪对结果的影响。
- 可分别设置 min_aclr_db 和 max_obw_hz。没填判据时只报告读数。gaps_hz 表示缺少的区间，coarse_bins_hz 列出过宽的原始格。受影响的指标为空。主信道缺测时无法计算任一邻道比。跨度内出现缺口时无法计算完整 OBW，其余覆盖完整的信道仍单独计算。

## 核对合成结果

从仓库根目录运行。以下两条命令都预期返回 1。

```sh
python3 ee-rf/scripts/spectrum.py ee-rf/assets/spectrum.csv ee-rf/assets/spectrum.json
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/spectrum-project.json --out reports/tx
```

[示例频谱](../assets/spectrum.csv) 中三个信道各宽 2 MHz。主信道 −60 dBm/Hz，积分为 2 mW，即 3.0103 dBm。下邻道 −100 dBm/Hz，上邻道 −90 dBm/Hz，ACLR 分别为 40 dB 和 30 dB。示例要求至少 35 dB，因此上邻道少 5 dB。99% 占用区间为 2,399,009,811 至 2,400,991,989 Hz，宽度 1,982,178 Hz，满足示例上限 2 MHz。

独立脚本返回 0 表示已列判据满足或未设置判据，查看 sampled_status 区分 within 和 unrated。已知超限返回 1，输入错误返回 2，仅覆盖不足返回 3。超限与缺测并存时保留 incomplete。项目工具对未评级检查返回 3。对比版本时保留频格边界、输入单位和配置，变化项将标为待复核。
