# 多端口 Touchstone 无源性检查

## 哪种激励会让总出射功率最大？

先确认被测对象应当无源，例如连接器、线缆、滤波器或无源 PCB 互连。核对端口顺序、参考面、参考阻抗和波定义。以下推导使用正实参考阻抗下的功率归一化波，所有端口在同一频率上保持相干。若对象包含带偏置的放大器，应按[有源稳定性](stability.md)和增益目标评估。

令入射波向量为 a，出射波为 b = Sa。总出射功率包含反射和传输。记 H 为共轭转置。

```text
总出射功率 / 总入射功率 = (aᴴ Sᴴ S a) / (aᴴ a)
所有非零 a 中的最大功率比 = λmax(Sᴴ S) = σmax(S)²
```

无源网络在每个频率都应满足 σmax ≤ 1。最大奇异值对应的单位右奇异向量给出一种最坏激励，各分量模平方是各端口入射功率占比，相位差决定叠加方式。整体相位任意，最大奇异值重复时最坏激励也可能不唯一。参见 [Ansys 无源模型判据](https://ansyshelp.ansys.com/public/Views/Secured/Electronics/v242/en/Subsystems/Circuit/Content/Circuit/Passivity.htm)。

逐端口单独激励仅检查 SᴴS 的对角元。若各列不正交，同时激励的交叉项可能使总功率比超过 1。只看各条曲线的幅度会漏掉相位信息。

## 分清无源、无损和互易

| 检查 | 理想条件 | 如何解释 |
| --- | --- | --- |
| 无源 | I − SᴴS 半正定 | 任意相干输入的总出射功率都不超过入射功率 |
| 无损 | SᴴS = I | 每列模平方和为 1，列之间正交。所有能量通道均须计入 |
| 互易 | S = Sᵀ | 正反传输复数相等，两端反射可以不同 |

例如匹配衰减器可同时无源、互易且有损。天线把功率辐射到空间时，仅统计馈电端口会看到功率减少，不能把差额全算成发热。参见 [Oregon State 散射矩阵讲义第 11 页](https://classes.engr.oregonstate.edu/eecs/fall2021/ece580/Lecture%20Notes/Andreas%20WeisshaarECE580_guest-lecture.pdf#page=11)。

## 出现超限时如何复核

1. 在最差频点附近加密扫频，记录超限量、端口激励和测量不确定度。重新装夹并用独立验证件复核 VNA 校准。对照原始测量与[夹具去嵌结果](deembed.md)，检查异常是否集中在夹具深衰减区。
2. 对全波结果复核端口波定义、网格加密与求解停止条件。保留原始复数数据。逐元素截幅会改变网络响应，也无法保证矩阵无源。参见 [Keysight InfiniiSim 手册第 125 页](https://www.keysight.com/us/en/assets/9018-06785/user-manuals/9018-06785.pdf#page=125)。
3. 分开报告理论界限和工程容差。有限频点全部通过只说明这些样点符合所选门限。若需时域仿真，还应检查拟合模型在样点之间和频带以外的无源性，另验因果性及稳定性。

## 复现逐端口检查漏掉的异常

从仓库根目录运行。第一条命令使用[故意构造的异常样本](../assets/coherent.s2p)，预期返回 1。第二条命令使用[屏蔽圆柱的 openEMS 双向仿真](../../ee-pcb-layout/references/stubs.md#双向激励与射频工具联用)，预期返回 0。

```sh
uv run ee-rf/scripts/passivity.py ee-rf/assets/coherent.s2p --trace
uv run ee-rf/scripts/passivity.py ee-pcb-layout/assets/stub-fine.s2p --max-reciprocity 0.01 --max-lossless 0.02 --power-tolerance 0.02
```

在第一个样本的 2 GHz 点，S11 = 0.6，S22 = −0.6，S21 = S12 = 0.6j。单独驱动任一端口的总出射功率比都是 0.72。改为两端等功率、端口 2 比端口 1 滞后 90° 时，两个端口的出射波都相长叠加。

```text
a = [1, −j]ᵀ / √2
b = [1.2, 1.2j]ᵀ / √2
‖a‖² = 1，‖b‖² = 1.44
```

矩阵仍然互易。它不能描述同一参考面下的理想无源互连。第二个样本的 321 个频点中，最大相干功率比约 0.99910，最大无损误差约 0.01135，分别位于 16.15 GHz 与 29.35 GHz。不同指标的最差频点可能不同。

### 输入与输出

- 工具接受单端 Touchstone，要求各端口的参考阻抗分别为固定正实数。若文件已转换为混合模式，优先取原始单端数据。用 `--lo` 和 `--hi` 选择文件范围内的闭区间，单位 Hz。只分析实有采样点，不插值。检查 first_hz、last_hz 和 max_gap_hz，确认采样覆盖。
- `--power-tolerance` 是允许总出射功率比高于 1 的绝对余量，默认 1e−12 用于浮点舍入。填 0.01 表示功率比允许至 1.01。raw_excess_samples 在应用余量前统计大于 1 的点数。调大余量不改变原始数据。
- `--max-reciprocity` 约束最大 |Sij − Sji|。`--max-lossless` 约束 SᴴS − I 的谱范数，即 max(|σmax² − 1|, |σmin² − 1|)。两个可选指标默认只报告。对隔离器无需强制互易，对耗散滤波器无需强制无损。示例中的容差仅用于算例回归。
- tests 逐项报告最差值、频率、限值及超限数量。failed_hz 合并不同指标超限的频点。worst_drive 始终对应最大功率比，列出归一化的各端口入射波与出射波，reference_port 的入射相位取零。零幅度的相位用 null 表示。所有启用的检查通过返回 0，超限返回 1，输入有误返回 2。

## 对照公开实测数据

使用 [scikit-rf 实测与仿真教程](https://scikit-rf.readthedocs.io/en/latest/examples/networktheory/Time%20domain%20reflectometry%2C%20measurement%20vs%20simulation.html)的[阶梯微带线文件](https://github.com/scikit-rf/scikit-rf/blob/master/doc/source/examples/networktheory/tdr_measurement_vs_simulation/measurement/P1-MSL_Stepped_140-P2.s2p)。同一文件也可用于 [TDR 定位](tdr.md#复跑公开实测阶梯微带线)。数据由上游发布，仓库未附原始测量文件。

```sh
uv run ee-rf/scripts/passivity.py P1-MSL_Stepped_140-P2.s2p --trace > stepped.json
python3 - <<'PY'
import json
with open("stepped.json") as stream:
    report = json.load(stream)
limit = report["tests"]["power_ratio"]["limit"]
for row in report["points"]:
    if row["single_port_ratio"] <= limit < row["power_ratio"]:
        print(row["hz"]/1e6, row["single_port_ratio"], row["power_ratio"])
PY
```

默认容差下第一条命令预期返回 1。此次复算的 10000 个频点中有 36 个超过界限，最大功率比约 1.00833，出现在 4 MHz。下表列出只有相干检查才发现的四点。

| 频率 | 单端激励最大功率比 | 相干最大功率比 |
| --- | ---: | ---: |
| 5 MHz | 0.998755 | 1.000587 |
| 6 MHz | 0.998079 | 1.001259 |
| 7 MHz | 0.998173 | 1.001740 |
| 8 MHz | 0.999493 | 1.002505 |

这些微小偏差描述记录下来的 S 参数。没有原始校准和重复测量的不确定度，无法判定异常来源。先复核低频校准有效性，再用相同测试链路的直通件作比较。
