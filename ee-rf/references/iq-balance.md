# 用单音检查 I/Q 失配和镜像抑制

参考 [ADI 镜像抑制与幅相失配分析](https://www.analog.com/en/resources/analog-dialogue/articles/mirror-mirror-on-the-wall-understanding-image-rejection-and-its-impact-on-desired-signals.html)。在被测接收机前注入一个已知频率、线性工作区内的连续单音。固定增益和数字校正状态，记录本振、采样率、通道顺序和共用频率基准。用已知上边带核对正频率方向，检查源与采集链自身的镜像。不要将独立的对侧发射信号归因于 I/Q 失配。

## 运行示例

在仓库根目录运行。两条命令都按 40 dB 示例目标判为超限，退出码为 1。

```sh
uv run ee-rf/scripts/iq_balance.py ee-rf/assets/iq-balance.csv ee-rf/assets/iq-balance.json
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/iq-balance.json --out iq-review
```

[合成记录](../assets/iq-balance.csv) 包含 257 个复样点，采样率 1 MS/s。令 θ = 2π × 73125 × n / 10⁶ + 0.75，I = 0.003 + 0.1 cos θ，Q = −0.002 + 0.104 sin(θ + 2°)，单位 V。实际拟合的直流偏置为 +3 mV、−2 mV，Q/I 幅度差约 +0.341 dB，正交误差 +2°。以 2.4 GHz 为中心，目标频率为 2 400 073 125 Hz，镜像位于 2 399 926 875 Hz。

- [配置](../assets/iq-balance.json) 中 offset_hz 是实测单音相对于中心的有符号频偏。CSV 使用 index,i_v,q_v 连续编号。也可输入 [.sigmf-meta 与配套数据](spectrum.md#读取-sigmf-二进制录制)，用 sigmf 对象选择片段和电压标定，采样率与中心频率可从元数据取得。
- 两路分别以常数、cos 和 sin 为基函数做联合最小二乘拟合，不要求记录恰好覆盖整数周期。记去直流后的 I = Re(A exp(jωt))，Q = Re(B exp(jωt))。理想 B = −jA。q_over_i_db 与 phase_error_deg 取 jB/A 的幅度分贝和相角。任一路幅度过小时相位不可用。
- 在 I+jQ 约定下，tone_v 和 image_v 分别为 |A+jB|/2、|A−jB|/2，是复指数系数的幅度。IRR 为 20 log₁₀(tone_v/image_v)。镜像幅度比小于 10⁻¹⁴ 时 irr_db 为空，不能据此宣称硬件具有无限抑制能力。
- ratio_error_pct 是用户给出的复镜像比绝对误差界限，以期望单音幅度的百分数表示。应包括信号源、测量链、有限动态范围与重复性影响。仅在受控合成验证时考虑填零。它不由残差自动推导。示例镜像幅度比 2.625%，给定 0.1 个百分点的误差后，范围为 2.525%–2.725%。40 dB 对应 1%。上界满足限值才通过，下界超限才判超限，跨限时返回 3。
- residual_pct 是复残差均方根与目标幅度之比。超过 max_residual_pct 时核对实际频偏、漂移、多音、非线性和采集连续性。目标低于 min_tone_v、整数样点触及量程端点、记录少于 8 点或相对直流或奈奎斯特边界的频率间隔不足两个记录频格，也返回 3。CSV 和浮点录制应另查削顶。输入格式错误返回 2。
- 单点结果不能证明全频带正交平衡。建议在相同增益、温度和校正状态下改变单音频偏与方向，逐点记录。比较不同板版次前，应先核对射频源和测量链参考面。
