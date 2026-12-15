# 射频匹配网络的损耗与公差

## 先区分回波损耗与负载收到的功率

把输入参考面放在匹配网络的源端，把负载参考面放在网络与天线的连接处。若有馈线，先按[馈点去嵌](feed.md)确认负载 S1P 的参考面。使用同一实数参考阻抗，按 [Keysight 反射测量说明](https://www.keysight.com/zz/en/assets/9018-40271/installation-guides/9018-40271.pdf#page=47)读取输入反射系数 Γ。对无其他功率出口的无源网络，以输入面入射功率为基准，有

```text
回波损耗 RL = −20 log₁₀|Γ|
反射功率占比 = |Γ|²
负载净吸收功率占比 = 1 − |Γ|² − 匹配网络耗散功率占比
```

例如两种方案的回波损耗都为 10 dB，反射功率都占 10%。若匹配网络分别耗散入射功率的 2% 和 12%，负载只能分别收到 88% 和 78%。若负载为天线，还要用辐射效率区分辐射功率和天线自身损耗。

## 给每个候选值配上实际器件参数

- **电感**　将绕组损耗电阻与 L 串联，再在整个支路两端并联寄生电容。远低于首个自谐振频率、并联电容影响很小时，可按工作频点的 Q 粗估串联电阻 R ≈ 2πfL/Q。高频电阻包含交流损耗，直接代入直流电阻可能低估发热。参见 [Coilcraft 射频电感选型](https://www.coilcraft.com/en-us/resources/application-notes/key-parameters-for-selecting-rf-inductors/)。
- **电容**　把 C、等效串联电阻 ESR 与等效串联电感 ESL 串联。接近串联自谐振时，阻抗降至接近 ESR，越过该点后呈感性。并联电容的接地焊盘和过孔还会增加回路电感。参见 [Murata 图 2-9 至 2-11](https://www.murata.com/en-sg/products/emc/emifil/library/knowhow/basic/s2-chapter06-p1)。
- **自谐振与安装**　电感在首个并联谐振附近阻抗升高，越过该点后可能呈容性。[Coilcraft 的自谐振测量说明](https://www.coilcraft.com/en-us/resources/application-notes/measuring-self-resonant-frequency/)展示了夹具与基板对结果的影响。接近谐振时优先用厂家宽带模型或实测复阻抗，核实模型是否已包含焊盘寄生。
- **公差与复测**　按具体料号读取绝对或百分比公差。例如 1 pF ±0.1 pF 对应 ±10%。同一组装配值应覆盖整个工作频带。分别记录回损最小点和负载功率最低点，必要时加密频点与元件取值。只扫公差端点可能漏掉区间内移动的谐振峰。打样后固定机壳、电池、馈线和仪器参考面再比较不同装配。

## 从馈点 S1P 评估候选装配

在仓库根目录运行，需 uv。第三条命令另需 ngspice。前两条命令会按各自的演示门限退出 1，分别保留原负载和已装网络的超限。

```sh
uv run ee-rf/scripts/feed.py ee-rf/assets/fed.s1p ee-rf/assets/feed.s2p --min-rl-db 10 --error 0.01 --export reports/antenna.s1p
uv run ee-rf/scripts/match_loss.py ee-rf/assets/match-loss.json --load reports/antenna.s1p
python3 -m unittest discover -s ee-rf -p test_match_loss.py
```

先检查第一条命令返回的 exported 字段。没有完整的标称 S1P 时，不能沿用之前的导出。也可只运行第二条并省略 --load，直接使用[配置](../assets/match-loss.json)指定的[已知负载](../assets/load.s1p)。以上 --load 命令只传递标称反射系数。整板报告中的 RF-16 通过 input_from 使用 RF-15 的完整去嵌结果，包含仪器端复反射误差和各文件的插值频点记录。单独运行时可用 [--feed-report](match_bounds.md) 复算。

### 设置器件模型

按从负载到源端的顺序写出候选网络。SL、PL 分别表示串联和并联电感，SC、PC 表示串联和并联电容。value 为电感 nH 或电容 pF。esr_ohm 是工作频段内假定不变的串联电阻。电感可填 parallel_pf，电容可填 series_nh，寄生项默认为零。自谐振与等效电路参见 [Murata 元件模型](https://www.murata.com/en-global/products/emc/emifil/library/knowhow/basic/chapter06-p6)。

对每个元件分别取标称值与 tolerance_pct 指定的正负端点，计算所有组合在每个频点的表现。以两个 ±5% 元件和三个频率为例，共检查 3 × 3 × 3 = 27 个点。ESR 与寄生参数在各角点保持不变。每个组合的 values 数组与输入元件顺序一致。

- min_rl_db 为输入回损下限，min_delivered_pct 为负载净吸收功率相对入射功率的百分比下限。require_reactance 为 true 时，元件在任一频点失去原来的感性或容性即判该方案超限。reactance_changed 给出从 0 开始的元件序号。
- baseline 保留直接连接负载的结果。installed 决定退出码，满足为 0，超限为 1，配置或求解出错为 2，误差区间跨越门限且无其他确定超限时为 3。recommended 从全部采样组合都满足的方案中选择最低负载功率占比最高者，无解时为空。要让直连参与候选排序，可添加空数组方案。
- 仅适用于无源单端负载、恒定实数参考阻抗和线性集总元件。模型假设没有额外传输线。需要计入源失配时，可将实际匹配网络测成 S2P，再按[换能功率增益](transducer.md)复核。

### 读懂最差工况

示例使用合成器件参数。各行分别报告回损最小点、负载吸收最小点和匹配网络损耗最大点，三列可能来自不同的工作点。

| 方案 | 最低回损 | 最低负载吸收 | 最高网络耗散 | 判定 |
| --- | ---: | ---: | ---: | --- |
| compact，3.3 nH，5 Ω | 16.99 dB | 88.81% | 10.23% | 吸收不足 |
| low_esr，3.3 nH，0.8 Ω | 17.02 dB | 96.54% | 1.81% | 通过 |
| alternate，3.0 nH，0.8 Ω | 19.07 dB | 96.85% | 2.20% | 通过 |
| two_parts，3.3 nH 并联后向源端串 10 pF | 14.59 dB | 94.83% | 2.03% | 回损不足 |

![四种方案各自最低负载功率点的功率分配](../assets/match-loss.svg)

图中每行三个占比来自同一工况。虚线标出负载吸收下限。

以 compact 的最低负载功率点为例，2.4 GHz 下电感取 3.135 nH。回损约 20.18 dB，仅 0.96% 入射功率被反射，但电感消耗 10.23%，负载只收到 88.81%。比较负载功率时需同时看耗散。

## 复算各支路功率

以负载入射波为 1，设归一化电压 v = 1 + ΓL，归一化电流 i = 1 − ΓL，元件归一化阻抗 z = Z/Z₀。从负载向源端递推。

```text
串联支路    耗散 = Re(z) |i|²       v ← v + z i
并联支路    耗散 = Re(1/z) |v|²     i ← i + v/z
输入入射    Pin = |(v + i)/2|²
输入反射    Γin = (v − i)/(v + i)
负载净吸收  (1 − |ΓL|²) / Pin
```

各支路耗散除以 Pin 后保存到 component_pct，统一换算成百分比。balance_error 是反射、负载吸收和各支路耗散之和偏离 1 的绝对值，以比例表示。

[独立交流网表](../assets/match-loss.cir) 在 2.45 GHz 用串联 RC 实现 25 − j25 Ω 的已知负载。two_parts 标称值下，ngspice 算得负载吸收 97.600%、电感耗散 1.512%、电容耗散 0.243%、反射 0.645%。这项测试核对的是线性网络的功率分配，天线辐射效率仍需实测。
