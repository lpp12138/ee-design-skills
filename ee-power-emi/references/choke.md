# 共模扼流圈的四端口分析

## 从单端端口读懂模式转换

按 [Murata 图 3-3、3-4](https://www.murata.com/en-global/products/emc/emifil/library/knowhow/basic/s2-chapter03-p1) 标出两对端口。沿噪声传播方向，端口对 1 接噪声源，端口对 2 接接收侧。对照厂商测试接线图，把单端 S4P 的四个编号逐一映射到输入正、输入负、输出正、输出负。不要按封装引脚顺序猜测。若一端正负对调，差模相位会翻转 180°，仅看幅度容易漏掉接线错误。

混合模下标先写输出模式，再写输入模式。21 表示从端口对 1 传向端口对 2。

| 参数 | 传播方向 | 选型时检查 |
|---|---|---|
| Scc21 | 共模 → 共模 | 干扰频段的共模衰减 |
| Sdd21 | 差模 → 差模 | 信号通带内的差模损耗 |
| [Scd21](https://product.tdk.com/en/contact/faq/emc-components-0035.html) | 差模 → 共模 | 差模激励在输出侧产生多少共模噪声 |
| [Sdc21](https://www.murata.com/en-eu/products/emc/emifil/library/pickup/immunity-measures-for-industrial-equipment) | 共模 → 差模 | 外来共模干扰转为差模误差的程度 |

## 从器件曲线到线束读数

[TDK 汽车以太网示例图 5](https://product.tdk.com/en/techlibrary/productoverview/cmf_act45l.html) 展示了如何同时检查信号通过和共模抑制。用于电源线时另核对额定电流、绕组直流压降、温升和偏置条件。信号线示例的通带要求不能直接套用。

若两线端接不对称，即使器件自身的 Scd21 很低，系统仍可能产生共模。保留两线复数电压，用[同步双通道测量](modes.md)核对幅相。令每线差模分量为 D，共模分量为 C，两线读数分别取 |C + D| 和 |C − D|，再折算为 dBµV。只知道两个模式的幅度时，单线幅度只能限定在两者幅度差的绝对值与幅度之和之间。

## 把双通道相量送入四端口模型

从仓库根目录运行。第一条命令用[三频点合成基线](../assets/choke.csv)，后两条从[时域示例](../assets/modes.csv)重新产生基线。两个预测都预期返回 1，表示有频点超出演示目标。

```sh
uv run ee-power-emi/scripts/choke.py ee-power-emi/assets/choke.json
uv run ee-power-emi/scripts/modes.py ee-power-emi/assets/modes.csv \
  --lo 800000 --hi 2400000 --window rect --csv reports/through.csv
uv run ee-power-emi/scripts/choke.py ee-power-emi/assets/choke.json \
  --capture reports/through.csv
```

1. 直通时以短接线代替待测器件，两线同时采集，保留通道校准和共同时间原点。示例单音对齐 FFT 栅格，因此选矩形窗。读取 hz、status 和 v1_re_v、v1_im_v、v2_re_v、v2_im_v，实部和虚部均为伏特 RMS。若探头与端口之间还有线缆和衰减器，先还原到端口参考面。仅有 dBµV 读数无法恢复相位。
2. 在[配置](../assets/choke.json)中填写 network 与 baseline 的相对路径，ports 按源正、源负、负载正、负载负填写从 1 开始的端口号。输入单端四端口 S4P，参考阻抗为正实数。检查频段和参考面，按 [Keysight 混合模参数说明](https://www.keysight.com/us/en/assets/7018-01864/application-notes-archived/5989-8863.pdf#page=4) 区分器件的模式转换与端接后的电压比。
3. 各阻抗写作 [实部, 虚部]，单位 Ω。source_cm 和 source_dm 是每线模态源阻抗，假设源内阻在模态基底下没有交叉项。线间差模阻抗除以 2 得到 source_dm，两线并接测得的共模阻抗乘 2 得到 source_cm。load_plus、load_minus 为两线各自到公共参考的负载。随频率变化时可在 CSV 添加同名前缀的 _re、_im 列覆盖相应配置，例如 load_plus_re、load_plus_im。两列须成对填写。
4. 检查 skipped。仅使用 status 为 ok 且 S4P 有同频样本的行，相对频差容许 10⁻⁹。缺测时优先补扫对应频点。退出码 0 表示所给样本全部满足，1 表示至少一个频点超限，2 表示输入或求解错误，3 表示未见超限但覆盖不完整。incomplete 独立记录缺测。

### 预测量如何解释

先从直通电压向量 V₀ 还原诺顿激励 I = (Ys + YL)V₀。Ys 为源模态导纳换回两线后的矩阵，YL 为两个负载的对角导纳。保持激励不变，联立端口方程 V = √Z₀ (1 + S)a 及 I网络 = (√Z₀)⁻¹ (1 − S)a 求输出。这里 1 表示单位矩阵。分别用直通共模、差模激励求出两列响应，再按复数相加。cm_from_dm_dbuv 是直通差模对输出共模的贡献，包含器件与端接共同影响。精确抵消时显示下限为 −300 dBµV。

[合成 S4P](../assets/choke.s4p) 用 10 µH、9 µH 同向耦合绕组，耦合系数 0.985，串联 0.15 Ω 和 0.22 Ω。源每线共模 100 Ω、差模 5 Ω，两线负载分别为 45 Ω 和 55 Ω。每线目标 52 dBµV，另留 2 dB。表中裕量取两线较差者。

| 直通激励 | 正线 dBµV | 负线 dBµV | 裕量 dB |
|---|---:|---:|---:|
| 0.8 MHz 纯差模 | 45.67 | 46.28 | +3.72 |
| 1.6 MHz 混合 | 53.58 | 52.26 | −3.58 |
| 2.4 MHz 纯共模 | 53.33 | 53.44 | −3.44 |

![1.6 MHz 两线相量图，蓝色为差模分量，橙色为共模分量，绿色为各线合成结果](../assets/choke.svg)

时域示例只含 0.8 和 2.4 MHz 两个单音，因此回放最差点变为 2.4 MHz 负线。比较其他负载时保留原采集条件，按下节用 load_cases 重算各自的直通电压。

运行 `python3 -m unittest discover -s ee-power-emi -p test_choke.py`，用[独立 ngspice 耦合绕组网表](../assets/choke.cir)分别激励两线并叠加，核对三个频点的复电压。实测时另检查偏置饱和、布线寄生、回流路径与底噪。模型不包含开关工作点变化或接收机检波过程，逐频单音筛查不能替代传导发射复测。

## 保持激励不变，比较不同端接

当两线阻抗不一致时，先区分两个问题。一个是在同一端接下装入扼流圈能改善多少，另一个是已经装了扼流圈，换一套端接后读数变化多少。前者用于评价插损，后者反映对测量条件的敏感性。关于实际工作点的源阻抗对滤波效果的影响，参见 [IET Power Electronics 的滤波器设计研究](https://ietresearch.onlinelibrary.wiley.com/doi/full/10.1049/iet-pel.2020.0493)。

保留原始测量对应的 load_plus 和 load_minus。在配置中加入下列字段。[示例](../assets/choke.json)已包含这两组端接，运行本页第一条命令即可复现。

```json
{
  "load_cases": {
    "balanced": {"load_plus": [50, 0], "load_minus": [50, 0]},
    "reversed": {"load_plus": [55, 0], "load_minus": [45, 0]}
  }
}
```

每组可单独替换一根线，省略的线继承原工况该频点的阻抗。若需要扫复阻抗，在基线 CSV 增加例如 balanced_load_plus_re、balanced_load_plus_im 两列，优先于 balanced 内给定的常数。original 保留给原始端接。程序先还原每个频点的诺顿激励，再按新负载导纳 Yk 求解新直通电压。

```text
I = (Ys + YL) V₀
(Ys + Yk) Vk,直通 = I
每线 insertion_db = 20 log₁₀ |Vk,直通 / Vk,装入|
每线 change_db    = 20 log₁₀ |Vk,装入 / V原,装入|
```

各工况分别用自己的直通相量做模式分解。换端接后，原本纯差模的直通激励可能同时含有共模。直接改写原配置中的负载并保留同一份电压表会改变反推的激励。

![固定诺顿源的三组端接比较。空心点代表直通，实心点代表装入扼流圈后的线电压](../assets/choke_load.svg)

以 1.6 MHz 的 reversed 负线为例，换端接使装入后的电平从 52.26 降到 50.49 dBµV，minus_change_db 为 −1.77 dB。但新端接下直通只有 49.75 dBµV，装入后升高 0.74 dB，所以 minus_insertion_db 为 −0.74 dB。此时正线升至 54.92 dBµV，决定了跨工况最小裕量 −4.92 dB。若任一参与比值的电压达到显示下限，对应比值返回 null。

- worst、sampled_status 和命令退出码只评价原始端接。load_cases 下各组分别列出最差点、超限频点数与逐频结果。plus_through_re_v、plus_through_im_v 记录重算的正线直通相量，负线同理。
- envelope_worst 取原始和所有备选负载中裕量最小的有效样本。若项目要求所有负载都满足，在[整板报告](../../ee-sim-verify/references/project.md)里为 envelope_worst.margin_db 加上最小值 0 的约束。同时核对 incomplete 和 skipped，避免把缺测当作达标。
- [独立网表](../assets/choke_load.cir)将四组电路接到相同的受控源模型。测试分别激励两线，复算两种端接、三个频点、直通与滤后的 24 个复电压。实测换线束或切换负载后若工作模式、偏置或源阻抗发生变化，应重新采集基线。

若源阻抗未知，可先用[多端接辨识](norton.md)生成带逐频阻抗的直通表，再通过 --capture 载入，核对 skipped 和样本总数。

若源内部有模式转换，使用[耦合源辨识](norton.md#辨识源内部的模式转换)导出的完整模态导纳表。此时 cm_from_dm_dbuv 包含端接、源内部耦合与器件共同作用，不能单独归因于扼流圈。
