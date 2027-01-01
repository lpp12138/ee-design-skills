# 从双端口 S 参数检查放大器稳定性

先明确问题。在指定偏置和温度下，假定器件在参考端接下内部稳定，任取被动源与负载（|ΓS|、|ΓL| 均不超过 1），小信号双端口是否仍满足稳定条件？本检查只覆盖文件中实际评估的频点。

## 准备测量

参照 [Keysight E5072A 放大器测试指南](https://www.keysight.com/hk/en/assets/7018-03364/application-notes/5990-9974.pdf)，固定偏置与温度，记录输入功率，并降低驱动复测以确认处于线性区。对两个方向校准，端口 1 接输入，端口 2 接输出，统一到相同实数参考阻抗。若参考面位于夹具外，先明确是否要[去嵌入](deembed.md)。保留四个复数 S 参数，只有增益和回波损耗幅值无法还原反馈相位。尤其要核对 S12 的隔离度、噪声底和重复性。

## 逐频判读

按 [Steer《Microwave and RF Design V》§2.6.3–2.6.5](https://eng.libretexts.org/Bookshelves/Electrical_Engineering/Electronics/Microwave_and_RF_Design_V%3A_Amplifiers_and_Oscillators_%28Steer%29/02%3A_Linear_Amplifiers/2.06%3A_Amplifier_Stability) 的记号，conj 表示复共轭。先用复数计算行列式 Δ，再取模。

```text
Δ  = S11 S22 − S12 S21
K  = (1 − |S11|² − |S22|² + |Δ|²) / (2 |S12 S21|)
μ  = (1 − |S11|²) / (|S22 − conj(S11) Δ| + |S12 S21|)
μ′ = (1 − |S22|²) / (|S11 − conj(S22) Δ| + |S12 S21|)
```

- 非退化情形下，Rollett 判据要求同一频点同时满足 K > 1 和 |Δ| < 1。只看 K 可能误判。
- Edwards–Sinsky 判据可单独使用 μ > 1。交换端口后得到对偶判据 μ′ > 1。两者数值可不同，理想情况下对无条件稳定的判断一致。对照不同软件时用分子核实方向。接近 1 时复核扫频步长与测量误差，恰好等于 1 不满足严格不等式。
- 若 S12 S21 恰为零，K 的分母为零。此时输入与输出反射分别退化为 S11、S22，直接核对 |S11| < 1 且 |S22| < 1。测不到的反向传输仍有不确定度，不能擅自置零。

## 复测与边界

记录最差频点及其两侧频点。未通过时，结合实际源、负载反射系数和稳定圆检查匹配网络，不能由此断言样机已经起振。加密可疑频段，并覆盖工作带外、偏置网络响应及温度和电源角点。每次加入阻尼后同步复核增益、噪声和匹配。

[Keysight 高频电路稳定性分析](https://www.keysight.com/zz/en/assets/3121-1255/application-notes/Designing-for-Stability-in-High-Frequency-Circuits.pdf) 讨论了外部端口观测的局限。外部双端口可能看不到多级内部回路和差分电路的其他模态。大信号压缩、启动瞬态和未采样频段需要另行验证，可结合内部环路分析及实板频谱观测。

## 复算与定位

从仓库根目录运行。第一条包含带外采样点，预期退出码为 1。第二条只取 900 MHz 及以上的三个样本，退出码为 0。

```sh
uv run ee-rf/scripts/stability.py ee-rf/assets/amplifier.s2p --min-mu 1.1
uv run ee-rf/scripts/stability.py ee-rf/assets/amplifier.s2p --lo 9e8 --min-mu 1.1
```

[合成放大器](../assets/amplifier.s2p)在 100 MHz 时 K = 0.7825，|Δ| = 0.35，μ ≈ 0.7692，μ′ ≈ 0.8235。conditional_count 统计未满足无条件稳定判据的点数。可选 --min-mu 为两方向增加下限，不能低于 1。即使指定 1，基本判据仍要求严格大于 1。violations 和 failed_hz 同时包含基本判据失败和附加裕量不足的样本。minimum_mu 和 at_hz 取全带最小的有限 μ 或 μ′ 及其频率。退化情形中无定义或无穷大的因子用 null 表示，仍需查看 unconditional。

--lo 和 --hi 以 Hz 指定闭区间，只评估区间内原始样本。越界、空频段或无效输入返回 2。所有采样点均满足要求返回 0，否则返回 1。采样间隙内可能遗漏窄带异常。

### 复现最差端接

points 中 input 给出改变负载时的最大输入反射幅度 max_abs，output 对应改变源时的最大输出反射幅度。termination_deg 是实现该最大值的单位模端接相位，按度表示。它是数学边界条件，用于在仿真中复现结果。不要据此直接改变带偏置硬件的端接。

令 a = S11、b = S22、p = S12 S21。输入反射为 a + p ΓL / (1 − b ΓL)。当 |b| < 1 时，被动负载单位圆的映射圆心为 a + p conj(b)/(1 − |b|²)，半径为 |p|/(1 − |b|²)。最大幅度为圆心模加半径。输出方向交换 a 和 b。100 MHz 样例在负载反射相位 0° 时达到约 1.2143。双向耦合且分母在被动端接范围内可能为零时对应结果为 null。无耦合时相位无关。

### 用公开测量核对 K

按[去嵌入示例](deembed.md)取得 scikit-rf 的 P1-MSL_Thru_100-P2.s2p。以下命令仅取 4 MHz，可与 scikit-rf 的 Network.stability 数组逐点对照。

```sh
uv run ee-rf/scripts/stability.py P1-MSL_Thru_100-P2.s2p --lo 4e6 --hi 4e6
```

这条微带线的测量文件在该点得到 K ≈ 1.00000135，但 |Δ| ≈ 1.003506，μ ≈ 0.99342。只检查 K 会漏掉这个点。被动直通件出现这种读数时，先复核校准、动态范围和数据被动性。这个例子用于核对计算，不能据此认定微带线有源或发生振荡。

## 已知源和负载反射上限时

参照 [Analog Devices / Maxim 应用笔记 1851](https://www.analog.com/en/resources/technical-articles/lownoise-amplifier-stability-concept-to-practical-considerations-part-2.html) 对稳定圆及端接区域的讨论。若系统已给出源和负载反射系数幅度的上限，可在同一端口参考面分别指定 `--source-max` 与 `--load-max`。两者均在 0 至 1 之间，包含端点，允许任意相位。回波损耗下限 RL（dB）对应半径 10^(−RL/20)。输入的半径应包含电缆、匹配公差和负载工况的变化。

在仓库根目录运行。两个命令都保留无条件判据的失败，预期返回 1。

```sh
uv run ee-rf/scripts/stability.py ee-rf/assets/amplifier.s2p --source-max 0.8 --load-max 0.9
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/bounded-stability.json --out rf-bounds
```

令 a = S11、b = S22、p = S12 S21、源反射为 s、负载反射为 l。检查的端接分母可分解为

```text
D = (1 − a s)(1 − b l) − p s l
  = (1 − b l) [1 − s (a + p l / (1 − b l))]
```

若负载圆盘包含 1/b，取 s = 0 即得奇异组合。源端同理。否则将 l 写成负载半径乘单位圆盘内的复数，求输入反射系数的最大模。该值乘源半径得到 `source_loop_max`。若达到或超过 1，取最差负载相位并令源反射为输入反射系数的倒数，即得使 D 为零的端接。对调端口再核对 `load_loop_max`。失败时 `bounded.singular_pair` 给出源、负载反射的实部和虚部及代回 D 的残差。与单位边界极近的情况应考虑浮点舍入和实测不确定度。

示例 100 MHz 下，输入反射最大模约 1.1164，乘源半径后约 0.8932。对偶方向约 0.8700。给定两端反射范围内未检出奇异组合，任意被动端接的无条件判据仍未通过。受限结果只覆盖列出的频点和假设的端接范围，不能证明闭环极点位置或实际电路没有振荡。无条件判据及 `--min-mu` 继续决定工具退出码，附加结果见 `bounded.failed_hz`。
