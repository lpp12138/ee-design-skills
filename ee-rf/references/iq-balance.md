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

## 用独立记录验证固定校正矩阵

[ADI ADRV9001 用户指南的正交校正章节](https://www.analog.com/media/en/technical-documentation/user-guides/adrv9001-ug1828.pdf#page=157) 区分不随频率变化的失配和随频率变化的失配。这里仅验证固定的两通道线性校正。保持接收链、增益、中心频率、采样率、量程和已有校正状态一致，分开采集标定和验证记录。改变单音相位及偏移方向，核查带内不同位置的残余镜像。若频偏变化后明显恶化，应另查滤波器响应、群延迟和频率相关校正。

在仓库根目录执行。第一组位置参数给出[验证记录](../assets/iq-check.csv)与[验证判据](../assets/iq-check.json)，--calibration 后面给出用于求系数的记录和配置。

```sh
uv run ee-rf/scripts/iq_balance.py ee-rf/assets/iq-check.csv ee-rf/assets/iq-check.json \
  --calibration ee-rf/assets/iq-balance.csv ee-rf/assets/iq-balance.json \
  --max-condition 2 --corrected-csv corrected.csv
uv run ee-rf/scripts/iq_balance.py corrected.csv ee-rf/assets/iq-check.json
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/iq-check.json --out iq-check
```

- 以 I 路为参考，设标定得到的 Q/I 幅度比为 g，相位误差为 φ。两路先减去标定记录的直流偏置。令 I′ = I，Q′ = (Q/g − I sin φ)/cos φ。报告 correction 给出减去的直流电压和作用于列向量的矩阵。验证记录只用于测量前后变化，校正不使用该记录重新求系数或重置直流偏置。
- 示例用 +73.125 kHz 标定，增益比 1.04，相位误差 2°。另一段 −126.25 kHz 单音的幅度比为 1.042，相位误差 2.15°，直流偏置也改变。校正前后 IRR 分别约 31.11 和 55.78 dB。校正后 I 路仍有 0.2 mV 偏置。报告以校正后结果判定，验证配置中的 ratio_error_pct 应覆盖标定系数误差和复测链误差，工具不会自动推算该界限。
- --max-condition 是允许的最大矩阵二范数条件数，示例值 2 仅用于演示。条件数过大、正交方向反转、通道缺失、信号过弱或记录削顶时需重新检查。未通过或证据不足时不生成校正文件。导出使用新文件名，保留原始样点编号，不覆盖已有文件。校正后 CSV 可按前述单音方法复核。
- 拒绝完全相同的数值序列、同一 SigMF 数据集中的重叠区间，以及中心频率、采样率或 SigMF 通道不同的记录。不同文件中的局部复制和设备状态变化仍需人工确认。标定样点指纹写入 criteria，用于报告比较。只有两个已测频偏的合成验证，不能外推到完整带宽或其他增益档。
