# 发射信道功率、邻道泄漏与占用带宽

## 先核对频谱仪导出量

1. 记录发射模式、调制、功率档、占空比、触发门控、参考面、衰减和校准状态。比较两次测量时固定积分频段、检波器、窗函数和平均方式。检查过载指示，改变输入衰减复测，确认邻道读数未被仪器自身失真或噪底主导。
2. 按 [Keysight 信道功率说明](https://www.keysight.com/bz/en/assets/9018-05631/user-manuals/9018-05631.pdf#page=114) 区分通道内总功率与归一到 1 Hz 的功率密度。使用功率域平均的数据。CSV 每行用 lo_hz、hi_hz 明确一个频格的两个边界，按频率升序排列，可不等宽，不能重叠。行内只允许以下三种电平列之一。

| 列名 | 输入定义 | 换算成 mW/Hz |
| --- | --- | --- |
| psd_mw_hz | 线性功率谱密度，mW/Hz，可为零 | 直接使用 |
| psd_dbm_hz | 该格平均功率谱密度，dBm/Hz | 10 的（读数 ÷ 10）次方 |
| power_dbm | 非重叠频格内的积分总功率，dBm | 先换算成 mW，再除以整个频格宽度 |

普通扫频仪显示的 dBm 点值可能来自重叠的分辨率滤波器。不要把它直接当作独立频格功率，也不能默认频率步长等于等效噪声带宽。只有中心频率和原始读数时，先根据仪器说明取得已归一的功率密度和有效边界，或使用仪器的信道功率功能。EMI 峰值、准峰值 dBµV 和 VNA S 参数也不适用于此输入。

## 定义积分区域

- [配置样例](../assets/spectrum.json) 的 span_hz 是占用带宽计算范围，main_hz 是主信道范围。可用 adjacent_hz 指定任意命名的邻道，省略时只计算主信道和占用带宽。所有信道均用 Hz 边界，必须位于 span_hz 内，允许共用端点。max_bin_hz 限制原始频格宽度，切割后仍按原宽检查。
- 每个频格内假设密度均匀，取与目标信道相交部分的宽度乘密度，按 mW 求和后换回 dBm。窄峰恰好跨边界时需加密频格复核。ACLR 取主信道功率减邻道功率，单位 dB，越大越好。relative_dbc 采用相反方向。比较前核对厂家显示约定及信道滤波方式，参见 [Rohde & Schwarz 邻道泄漏说明](https://www.rohde-schwarz.com/us/products/test-and-measurement/analyzers/signal-and-spectrum-analyzers/understanding-adjacent-channel-leakage-ratio-aclr_258371.html)。本工具只实现矩形积分，不实现特定制式的加权滤波。
- 按 [Keysight 占用带宽说明](https://www.keysight.com/tn/en/assets/9018-04190/user-manuals/9018-04190.pdf#page=224) 对 span_hz 内的功率从两端累积。occupied_percent 默认 99，每端去掉总功率的 0.5%，在边界格内按功率比例求位置。输出上下边界及其差值。扩大跨度和减小频格各复测一次，检查截断和带外底噪对结果的影响。
- 可分别设置 min_aclr_db 和 max_obw_hz。没填判据时只报告读数。gaps_hz 表示缺少的区间，coarse_bins_hz 列出过宽的原始格。受影响的指标为空。整个信道积分为零时，zero_power 为真，功率对数和相关比值留空并标为证据不足。主信道缺测时无法计算任一邻道比。跨度内出现缺口时无法计算完整 OBW，其余覆盖完整的信道仍单独计算。

## 核对合成结果

从仓库根目录运行。以下两条命令都预期返回 1。

```sh
python3 ee-rf/scripts/spectrum.py ee-rf/assets/spectrum.csv ee-rf/assets/spectrum.json
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/spectrum-project.json --out reports/tx
```

[示例频谱](../assets/spectrum.csv) 中三个信道各宽 2 MHz。主信道 −60 dBm/Hz，积分为 2 mW，即 3.0103 dBm。下邻道 −100 dBm/Hz，上邻道 −90 dBm/Hz，ACLR 分别为 40 dB 和 30 dB。示例要求至少 35 dB，因此上邻道少 5 dB。99% 占用区间为 2,399,009,811 至 2,400,991,989 Hz，宽度 1,982,178 Hz，满足示例上限 2 MHz。

独立脚本返回 0 表示已列判据满足或未设置判据，查看 sampled_status 区分 within 和 unrated。已知超限返回 1，输入错误返回 2，仅覆盖不足返回 3。超限与缺测并存时保留 incomplete。项目工具对未评级检查返回 3。对比版本时保留频格边界、输入单位和配置，变化项将标为待复核。

## 从 I/Q 电压得到双边功率谱

使用[合成复包络](../assets/iq.csv)和[采集参数](../assets/iq.json)。从仓库根目录运行。第一条输出功率复核结果和可复用的线性频谱 CSV，使用未占用的输出路径。第二、三条都应报告上邻道超限并返回 1。

```sh
uv run ee-rf/scripts/iq.py ee-rf/assets/iq.csv ee-rf/assets/iq.json --csv tx-bins.csv
python3 ee-rf/scripts/spectrum.py tx-bins.csv ee-rf/assets/spectrum.json
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/iq-project.json --only TX --out reports/iq-tx
```

### 样点与幅度约定

- CSV 列顺序为 index,i_v,q_v。index 是连续递增的整数采样序号，电压单位 V。先查仪器导出的幅度定义、探头和外部衰减校正、输入参考面及阻抗。原始 ADC 码、归一化幅度或 dBFS 需先按仪器标定换算。用功率和频率已知的单音复核，建议分别测上下边带。
- 采用 z = I + jQ，正频率复指数对应 center_hz 以上。反向频谱需核对 Q 极性和下变频方向。保留直流分量，避免把中心载波与偏置一起删除。确认模拟抗混叠滤波和可用通带，采样带宽边缘未必是有效测量范围。
- voltage 为 rms 时，约定瞬时包络功率为 |z|²/R W。peak 对应实际射频电压 Re{z exp(j2πfct)}，按 |z|²/(2R) W 计算载波周期平均功率。R 是配置的实数负载 impedance_ohm。相同数值选错约定会带来约 3.0103 dB 偏差。功率守恒检查无法发现标定、接线或阻抗错误。

### 分段和功率守恒

参考 [SciPy Welch 文档](https://docs.scipy.org/doc/scipy/reference/generated/scipy.signal.welch.html) 的双边密度和窗函数归一化。每段 N 个样点，步长 N − overlap_samples，整条记录必须恰好分成完整帧。段长至少 4。window 选择 rect 或周期 hann。逐帧 FFT 的幅值平方除以采样率和窗平方和，按线性功率跨帧平均，再乘上述电压换算系数。复数双边谱保留正负偏移，不加倍，也不减去均值。

频格间距为 Fs/N。等效噪声带宽为 Fs × Σw²/(Σw)²。偶数 N 的奈奎斯特频格跨越频谱首尾，因此导出 N+1 行，首尾各半格，密度相同。奇数 N 导出 N 行。报告对照加窗并按窗能量归一化的时域功率与导出积分功率。raw_power_dbm 是整条记录的未加窗平均值，突发信号或非平稳数据可能与加窗结果不同。复核时保留门控条件、帧长和重叠率，改变帧长检查窄带峰与邻道积分是否收敛。

示例使用 120 个样点、6 MS/s、60 点周期 Hann 窗和 30 点重叠，共 3 帧，频格间距 100 kHz，等效噪声带宽 150 kHz。相对中心 2.4 GHz 的三音分别是 +200 kHz 的 0 dBm、−2 MHz 的 −40 dBm 和 +2 MHz 的 −30 dBm。积分得到下邻道 40 dB、上邻道 30 dB。99% 占用带宽约 294.65 kHz，受本次选窗及频格宽度影响。该例只检查计算，不代表实际调制波形或仪器动态范围。

## 读取 SigMF 二进制录制

参照 [SigMF 官方规范的 Dataset、Global 与 Captures 定义](https://sigmf.org/) 核对采样格式、采样率和中心频率。将同名 .sigmf-meta 和 .sigmf-data 放在一起，传入元数据路径。工具按 I、Q 顺序读取复数分量。多通道按每个采样时刻的通道顺序交错。每段的中心频率取自该段的 core:frequency，采样率取自全局 core:sample_rate。配置中再次给出这两个值时必须与元数据一致。

### 用三音样例复跑

从 ee-rf 目录执行。生成器只向新目录写入由 [CSV 样例](../assets/iq.csv) 量化的 16 位小端样点与元数据。最后一条预期退出 1。

```sh
python3 scripts/iq_example.py tx-demo
uv run scripts/iq.py tx-demo/tx.sigmf-meta assets/iq-sigmf.json --csv tx-demo/bins.csv
python3 scripts/spectrum.py tx-demo/bins.csv assets/spectrum.json
```

[标定配置](../assets/iq-sigmf.json) 采用 10 µV/码，示例主信道约 0 dBm，下邻道 ACLR 约 40.0015 dB，上邻道约 29.9980 dB。量化后与原始电压 CSV 略有差异。项目计划沿用 iq → spectrum，替换 iq 的两个输入路径即可。

### 选取实际数据

在配置的 sigmf 对象中填写以下字段。每一行的单位都指向原始存储值，不按位宽自动归一化。

| 字段 | 约定 |
| --- | --- |
| capture、channel | 从 0 开始的采集段和通道编号，存在多个选项时必须显式指定 |
| start、count | 相对于所选段起点跳过的复数样点数及读取的样点数。默认从段首读到下一段之前。选择范围需能分出完整 FFT 帧 |
| volts_per_unit | 必填正值。每个原始存储单位对应的伏特数。若浮点分量已按 V 标定则填 1 |
| zero_code | I、Q 共用的零电压原始数值。无符号样点必须显式给出，其他格式默认 0 |

电压换算采用 (原始值 − zero_code) × volts_per_unit。按仪器增益和参考面核对校准值，不能从整数位宽推断满量程电压。浮点录制也可能已经归一化。检查 sigmf.rail_samples，任一整数分量等于其存储类型的最小或最大值就计入一次。触及端点提示可能削顶，独立分析返回 3 并保留频谱供排查。项目会将待复核状态传给下游，即使观测到超限也会同时保留证据不足。单独导出的密度 CSV 不含这个状态。浮点数据或有效位数低于存储位宽的 ADC 仍需另查量程。

支持 SigMF 1.x 的 ci8、cu8、ci16、cu16、ci32、cu32、cf32、cf64，超过 8 位的类型须含 _le 或 _be 后缀。仅处理从零开始、明确分段、无额外头尾字节的标准数据对。暂不处理实数采样、压缩归档、自定义数据文件、非零 core:offset 或必需扩展。若提供 core:sha512，将先读取完整数据文件核对摘要。工具检查读取所需字段，完整规范校验可另用 SigMF 实现执行。
