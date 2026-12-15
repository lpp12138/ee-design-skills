# 接收机噪声与灵敏度预算

先标出输入参考面和信号方向。以天线接头为参考面时，从该处向后逐级列出馈线、滤波器、低噪声放大器（LNA）和后级。每一级采用同一工作频点、偏置和温度下的数据。将混频器的单边带或双边带定义与镜像滤波条件一起记录。

## 将各级附加噪声折算到输入端

按 [ADI 高速设计手册第 3 章](https://www.analog.com/media/en/training-seminars/design-handbooks/High-Speed-Design-Techniques/Section3.pdf#page=47) 的 Friis 级联方法，用线性可用功率增益 G 和线性噪声因子 F 计算。假设各级匹配，附加噪声互不相关，带内增益与噪声因子近似平坦。参考温度 T₀ 固定为 290 K。

```text
Gᵢ = 10^(增益_dB / 10)
Fᵢ = 10^(NFᵢ_dB / 10)
Tₑᵢ = T₀ (Fᵢ − 1)
T接收机 = Tₑ₁ + Tₑ₂ / G₁ + Tₑ₃ / (G₁ G₂) + …
NF级联_dB = 10 log10(1 + T接收机 / T₀)
```

对于温度均匀、匹配且损耗来自耗散的无源器件，令 L = 10^(正插损_dB / 10)，则 G = 1/L，Tₑ = (L − 1) T物理。仅在 290 K 时，非零插损的 dB 数才等于该级 NF 的 dB 数。反射引起的传输下降不能全部当作发热损耗。推导见 [Rutgers 天线教材 §16.8](https://eceweb1.rutgers.edu/~orfanidi/ewa/ch16.pdf#page=11)。

**手算对照**　取 350 K 的衰减器 L = 2，以及 G = 100、F = 1.5 的 LNA。两者附加噪温分别为 350 K 和 145 K。衰减器在前时接收机噪温为 350 + 2 × 145 = 640 K。LNA 在前时为 145 + 350 / 100 = 148.5 K。两种顺序总增益都为 50。选择滤波器位置时还要核对带外阻塞、压缩和互调。

## 从噪温得到灵敏度

天线噪温 T天线描述输入参考面处的可用噪声，受方向图、天空、地面和天线自身损耗影响。若噪温已经折算到馈线末端，别再把这段馈线计入后续级联。按 [TI SNAA329 第 5 节](https://www.ti.com/lit/an/snaa329/snaa329.pdf#page=12) 的接收灵敏度关系，使用实际系统噪温计算输入等效噪声。

```text
T系统 = T天线 + T接收机
N输入_dBm = 10 log10(k T系统 B等效 / 0.001 W)
灵敏度_dBm = N输入_dBm + 所需信噪比_dB
```

k = 1.380649 × 10⁻²³ J/K。T天线为 290 K 时，才可直接套用约 −174 dBm/Hz 加带宽项和级联 NF。已用 T系统 时不要重复加 NF。给定同一误码率要求，灵敏度值越负，能接收的信号越弱。

采用与噪声功率谱约定一致的等效噪声带宽，单位 Hz。对白噪声，将功率响应 |H(f)|² 的积分除以参考通带功率增益。以单边一阶低通为例，等效带宽为 π/2 倍的 −3 dB 带宽，直接代入后者会低估噪声约 1.96 dB。见 [ADI MS-2066 带宽示例](https://www.analog.com/media/en/technical-documentation/technical-articles/ms-2066.pdf#page=12)。

## 用测量检查预算

- 按 [Keysight 噪声系数测量指南 §3.10](https://www.keysight.com/us/en/assets/7018-06829/application-notes/5952-3706.pdf#page=38) 记录噪声源校准、前置线缆损耗与实际温度，统一测量面后再比较 NF。失配明显时需复核源阻抗和器件噪声参数，单独的 S2P 无法给出有源器件的噪声系数。
- 用目标调制方式、码率、包长和误码率或丢包率门限确定所需信噪比。若给的是 Eb/N₀，先按一致的比特率和等效带宽换算。逐步降低校准后的输入信号功率，记录达到门限的实测值。另行测试邻道干扰、强阻塞和装机环境，避免把热噪声预算作为实测接收距离。

## 复算示例

从仓库根目录运行。第一条使用 Python 标准库。因为两条候选链路中有一条未达到示例要求，预期退出码为 1。第二条独立核对无源衰减器的噪声因子。

```sh
python3 ee-rf/scripts/receiver.py ee-rf/assets/receiver.json
ngspice -n -b ee-rf/assets/pad-noise.cir
```

[示例配置](../assets/receiver.json)在 stages 中定义器件，在 chains 中按信号方向排列器件名，允许同一器件模型重复使用。每条链路都从同一 source_k 起算。无源耗散级填写正值 loss_db 与绝对温度 physical_k，已有噪声系数的级填写 gain_db 和 nf_db。不要把 [失配换能增益](transducer.md) 直接代入匹配级联模型。

通道带宽有两种输入方式，二选一。

- enbw_hz 直接给出等效噪声带宽。
- response_csv 相对于 JSON 文件定位。[示例](../assets/channel.csv)在载频两边按 offset_hz 递增排列，必须包含零偏移。gain_db 是通道功率增益的 dB 值。脚本对每个点扣除中心增益，换算成线性功率比，用梯形积分求整个频偏区间的等效带宽。不要再乘二。仅积分给出的范围，检查 bandwidth.edge_relative_db 并扩大扫频范围、加密网格验证收敛。此响应描述最终通道选择性，假定各级折算到输入端的噪声谱在相关范围内平坦。

解调条件可填 required_snr_db，或同时填 required_eb_n0_db 和 bit_rate_bps，后者按 SNR = Eb/N₀ + 10 log10(比特率 / 等效带宽) 换算为 dB。核对比特率与 Eb 使用相同的编码前后口径。

示例等效带宽约为 1.078 MHz，两种顺序的总增益均为 35.5 dB。灵敏度上限为 −101 dBm。

| 顺序 | 级联 NF | 灵敏度 | 裕量 |
| --- | ---: | ---: | ---: |
| 馈线 → 滤波器 → LNA → 后级 | 3.919 dB | −99.729 dBm | −1.271 dB |
| 馈线 → LNA → 滤波器 → 后级 | 2.071 dB | −101.577 dBm | +0.577 dB |

按 stages 中的 input_contribution_k 找到主要附加噪声来源。max_sensitivity_dbm 是所有候选共用的上限。任一候选超限时 failed 列出对应名称并返回 1，全部满足返回 0。省略上限时只比较候选，返回 unrated 和 0。输入错误返回 2。

[校验网表](../assets/pad-noise.cir) 在 290 K 使用 50 Ω 源、匹配 T 型衰减器和不引入额外热噪声的受控源负载。用 ngspice 的输入等效噪声电压谱密度 inoise_spectrum 的平方除以 4 k × 290 × 50，得到噪声因子约 4，与 6.021 dB 插损一致。这个验证只覆盖匹配无源级。
