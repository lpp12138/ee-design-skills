# 从设计文件到验证结果

## 可直接运行的分析

安装 uv，SPICE 另需 PATH 中的 ngspice。以下从技能目录执行。也可在已有 numpy 和 scikit-rf 的环境中用 python 替换 uv run。

```sh
uv run scripts/check.py spice assets/line.cir --limit 1.2
uv run scripts/check.py spice assets/pdn.cir --limit 0.1
uv run scripts/check.py spice assets/settle.cir --target 1 --lo 1e-6 --limit 0.00012207
uv run scripts/check.py rf assets/demo.s1p --lo 2.4e9 --hi 2.48e9 --limit -10
uv run scripts/check.py emi assets/demo.csv
```

退出 1 表示采样点超出任一限值，0 包括未指定限值的描述性运行，参数或数据错误另报。示例限值全部虚构。lo 和 hi 只筛选已有样点，不插值。检查 first、last、max_gap 是否满足覆盖要求，单点结果不能代表频段。

- [ngspice 手册](https://ngspice.sourceforge.io/docs.html) 中查 wrdata 和 tran。自定义网表沿用 assets 中的 control 块，在临时工作目录生成 trace.dat，仅两列实数，第一列秒或 Hz，第二列待测量。模型引用使用绝对路径。target 把第二列转为相对目标的绝对偏差。测下限可在网表输出负值并反转限值。
- line.cir 将 15 Ω 驱动接到 50 Ω 理想线。改驱动总阻到 50 Ω 再比远端过冲和阈值穿越次数。后续用真实 IBIS 与提取模型确认。pdn.cir 在负载端注入交流 1 A，电压幅值数值等于阻抗 Ω。按分配的动态压降除以负载阶跃粗定目标，扫直流偏压后的电容和安装电感，并用负载瞬态复查。settle.cir 检查阶跃尾部，未模拟采样回踢。
- [scikit-rf Network](https://scikit-rf.readthedocs.io/en/latest/api/generated/skrf.network.Network.html) 读取标准 Touchstone，默认输出 20 log10 |S11|，显示下限 −300 dB。其余端口以参考阻抗匹配，默认全端口 50 Ω，--z0 指定文件预期值，不重归一化。检查 VNA 校准面、夹具、频率密度和实装状态。回波损耗为该值的相反数。
- EMI 输入为带一行标题的三列 CSV，频率 Hz 严格递增，修正后读数和同频限值使用相同对数单位。按检波器、带宽、端口和工况分别导出。输出读数减限值的 dB 差，正值超限。要求留 3 dB 时设 --limit -3。先确认线损、天线因子、放大器增益是否已补偿。数据比较不能替代法规测试。

## 双端口与窗口判定

```sh
uv run scripts/check.py rf assets/forward.s2p --parameter S21 --lower -3
uv run scripts/check.py rf assets/forward.s2p --parameter S12 --limit -30
```

按 [scikit-rf 网络参数](https://scikit-rf.readthedocs.io/en/latest/tutorials/Network_Parameters.html) 的输出、输入顺序，S21 指端口 1 激励、端口 2 输出。S11 和 S22 检查各端反射。对匹配参考阻抗下的无源二端口，插损不超过 3 dB 对应 S21_dB ≥ −3。示例第一条在 200 MHz 最差，−6.021 dB，裕量 −3.021 dB，退出 1。第二条检查反向隔离，退出 0。实测应使用双端口校准并确认方向。

三种模式都支持 --lower 下限与 --limit 上限，等于边界允许。margin 是所有采样点到适用上下限的最小有符号距离，负值表示越界。worst_at 给出最差点，violations 给出越界点总数，sampled_status 的 under 或 over 指最差点的方向。若同时指定 --target，先算绝对偏差，再套用限值。EMI 仍默认上限 0 dB。

## 接入真实工程

1. [KiCad CLI](https://docs.kicad.org/master/en/cli/cli.html) 先查本机子命令帮助。在工程目录运行 `kicad-cli sch erc --exit-code-violations -o erc.rpt board.kicad_sch` 和 `kicad-cli pcb drc --exit-code-violations -o drc.rpt board.kicad_pcb`，按版本增加 --refill-zones 和 --schematic-parity。核对排除项与未连接网络。其他 EDA 用原生规则引擎，导出规则、网络、层叠和报告。Gerber 用于核对铜、阻焊与钻孔，单独不足以证明网络正确。
2. 规则通过后按物理问题选模型。均匀走线用二维截面求解，过孔和连接器用三维多端口提取。Cadence Sigrity 流程见 [DDR 设计指南](https://resources.pcb.cadence.com/e-books-whitepapers/achieving-ddr-compliance-getting-it-right-the-first-time-3)。比对端口排序、阻抗、封装边界与 TDR。
3. 天线按 [openEMS 贴片教程](https://docs.openems.de/en/stable/octave/Tutorials/Simple_Patch_Antenna.html) 定义材料损耗、地、馈点、开放边界与近远场变换面。对网格及空气区域做收敛检查，分别导出 S11、方向图和效率。用 VNA 与暗室测量分别关联。上述 EDA 和场求解步骤需另外安装相应工具。
