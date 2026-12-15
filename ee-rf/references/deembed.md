# 从双端口测量中去除夹具

先标明 VNA 校准面、器件引脚截面和方向。组合路径为左夹具 → 器件 → 右夹具。按 [Keysight 夹具去嵌入应用笔记](https://www.keysight.com/zz/en/assets/7018-06806/application-notes/5980-2784.pdf) 核对连接器、焊盘、转接段和参考阻抗。测量面已移到器件端时避免重复扣除夹具。

## 已有夹具模型

在 ee-rf 目录运行。示例 [组合网络](../assets/embedded.s2p) 由 feed、filter 和反向 feed 级联生成，三个网络均为合成数据。左右夹具由同一模型描述，右侧模型文件的端口 1 朝向仪器，因此加 --flip-right。

```sh
uv run scripts/deembed.py assets/embedded.s2p --left assets/feed.s2p \
  --right assets/feed.s2p --flip-right --max-il-db 3 --export dut.s2p
```

- 仅去除一侧时只提供 --left 或 --right。左夹具从仪器指向器件，右夹具从器件指向仪器。可分别用 --flip-left、--flip-right 交换夹具端口。夹具方向错误也可能通过数学回代。用独立的已知标准件复测，并核对校准面和物理方向。
- 所有端口共用恒定正实参考阻抗。频段选择、显式插值、两端回波损耗和插损门限沿用[级联工具](cascade.md)。导出文件保留四个复数 S 参数。未给限值时为 unrated，退出 0。已指定判据满足时返回 0，存在超限返回 1，输入、奇异求解或执行错误返回 2。
- 示例组合最大插损为 6.820 dB。恢复的 [filter](../assets/filter.s2p) 插损为 2.499 dB，低于示例 3 dB 限值。将输出与已知原件的四个复数参数逐点比较，特别注意非互易网络的 S12 与 S21。

## 只有 2xThru 参考件

用与组合件相同的校准和采样设置，测量两个夹具直接连接的参考件。确认两侧满足等电长度拆分假设，检查夹具过渡与实际测量路径的差异。使用 [scikit-rf 的 IEEE P370 单端 NZC 方法](https://scikit-rf.readthedocs.io/en/latest/skrf/calibration/generated/skrf.calibration.deembedding.IEEEP370_SE_NZC_2xThru.html) 估计两侧网络。程序已将第二侧转换为沿整条链路的方向。此模式需要相同的完整谐波频点 Δf、2Δf、…、NΔf，不接受裁剪、额外插值或另一套夹具。

### 用公开实测数据复跑

从 [scikit-rf 实测目录](https://github.com/scikit-rf/scikit-rf/tree/master/doc/source/examples/networktheory/tdr_measurement_vs_simulation/measurement) 取下列两份 S2P，放在当前工作目录。选择 measurement 目录。[原实验记录](https://scikit-rf.readthedocs.io/en/latest/examples/networktheory/Time%20domain%20reflectometry%2C%20measurement%20vs%20simulation.html) 说明使用 Anritsu MS46524B 全双端口校准，从 1 MHz 扫到 10 GHz，共 10,000 点。

```sh
uv run scripts/deembed.py P1-MSL_Thru_200-P2.s2p \
  --thru P1-MSL_Thru_100-P2.s2p --export extracted.s2p
```

这里人为把 100 mm 参考线视作两侧夹具的组合，用 200 mm 线模拟含夹具测量。1 GHz 的 S21 约从 −0.600 dB 变为 −0.270 dB。与同一拆分模型的 scikit-rf dm.deembed 结果逐点对比，四个复数 S 参数的最大绝对差约为 1.1×10⁻¹⁵。该比较仅验证算法一致性，不能证明所提取的中间段与某条独立测量的 100 mm 线完全等效。仓库不附带第三方测量文件。

## 如何判断结果是否可用

工具直接求解除去夹具后的散射参数，不需要除以器件的 S21，因此允许器件存在传输零点。左夹具为 A、组合为 M 时，记 t = M11 − A11，D = A12 × A21 + A22 × t。剩余网络的 S11 = t / D，S21 = M21 × A12 / D。右侧通过交换端口应用同样的计算。夹具正反向传输为零或 |D| 小于 1e-14 时无法可靠求解。

| JSON 指标 | 公开数据示例 | 含义 |
| --- | ---: | --- |
| thru_split_max_residual | 0.01005 | 拆分后的两夹具重新级联与实测参考线之间的最大复数绝对差 |
| max_residual | 约 7×10⁻¹⁶ | 恢复器件重新加上同一对夹具与原始组合测量之间的最大复数绝对差 |
| max_noise_gain | 约 5.37 倍 | 固定夹具时，组合网络的小扰动传递到器件参数的最大局部放大倍数 |

noise_gain 为每个频点复数雅可比矩阵的最大奇异值，输入和输出均使用四个复数散射参数的欧氏范数。它只描述一阶灵敏度，不包含夹具参数误差、校准漂移和重复装夹的不确定度。检查 noise_gain_at_hz 附近的动态范围，结合独立验证件和重复测量判读。回代残差小不能抵消参考件拆分偏差。

测量对象只有一个端口时，按 [馈线与天线馈点去嵌](feed.md) 处理 S1P 和已知馈线 S2P。
