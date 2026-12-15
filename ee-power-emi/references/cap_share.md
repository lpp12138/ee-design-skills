# 并联电容分流与反谐振

[村田去耦应用手册第 3.5 节](https://e2e.ti.com/cfs-file/__key/communityserver-discussions-components-files/14/c39e.pdf#page=22) 说明了不同自谐振频率的电容并联时出现阻抗峰的原因。一组呈感性、另一组仍呈容性时，支路电流可能接近反相。即使测得的总电流较小，单颗纹波电流也可能超限。

## 先确认测点

- 采集整个电容组端口的净电流时，默认只在各组电容间分流。单颗电容的实测电流直接用 [cap_current.py](cap_current.md)。
- 采集负载电流时，加 `--include-feed` 并提供上游小信号串联 R、L 模型。若变换器闭环响应显著或上游存在独立交流激励，应另行测量各支路。单个电流通道无法区分多个独立激励。
- 两种模式均使用等间隔的 time_s,current_a，选稳态整数周期且不含重复终点。报告保留原始均值，分流仅使用交流分量。测点带宽和 RLC 模型需覆盖有贡献的频率。比较多种布局时，同一波形代表固定电流激励的假设，改板后需复测。

## 复算示例

```sh
uv run ee-power-emi/scripts/cap_share.py ee-power-emi/assets/cap_current.csv ee-power-emi/assets/cap_share.json
uv run ee-power-emi/scripts/cap_share.py ee-power-emi/assets/cap_current.csv ee-power-emi/assets/decap.json --select --include-feed
```

第一条使用[已装数量和两种布局](../assets/cap_share.json)。第二条把同一段合成波形当作负载电流，按[去耦选型规则](decap.md)先选组合，再核对分流。两条均预期返回 1。前者有单颗超限，后者选中的最低阻抗峰仍高于目标。选型按阻抗、成本和数量进行，不按发热排序。若选型可行但未设电容限值，分流判定为 unrated。

| 同一双频激励 | 标称回路 | 安装及共用电感降至 25% |
| --- | ---: | ---: |
| bulk 单颗有效值 | 2.477 A | 1.460 A |
| local 单颗有效值 | 2.023 A | 0.235 A |
| 两组合计 ESR 损耗 | 47.05 mW | 10.88 mW |
| 端口交流电压有效值 | 104.14 mV | 16.74 mV |

[双频合成电流](../assets/cap_current.csv) 的总交流有效值为 1.458 A。标称回路在 3 MHz 的 bulk 和 local 电流相对端口电流分别为 5.70 倍、5.72 倍，相位为 −86.0°、+83.9°。独立 [ngspice 网表](../assets/cap_share.cir) 在两频点用 1 A 激励求传递比，[测试](../test_share_spice.py) 复核电流矢量和、单颗损耗和端口纹波。电感调整仅为灵敏度示例，未从特定板材或走线几何提取。

## 配置与计算

`population` 为每组已装数量，0 表示未装。采用与 [decap.py](decap.md) 相同的 banks 和 cases。组内器件、焊盘和独立回路视为相同，不对称时拆成多组。n 颗并联时，独立电感与电阻除以 n，共用电感只计一次。mount_scale 影响独立安装电感和共用电感，`--shared-scale` 只额外缩放共用部分。参考 [AMD UG583 安装电感说明](https://docs.amd.com/r/en-US/ug583-ultrascale-pcb-design/Capacitor-Mounting-Inductance)。

对每个交流频点，组导纳为 Yk，端口阻抗 Z = 1 / ΣYk，组电流为 I × Z × Yk。各频点电流有效值平方相加后开方得到组有效值。单颗有效值为组有效值除以 n，单颗损耗为该电流平方乘以单颗 ESR。模型使用各工况固定 ESR，忽略支路互感、平面分布效应和温升反馈。

- 每组可设置 max_part_rms_a 和 max_part_loss_mw。只评价已设置的上限，结果包含单颗余量和 exceeded。超限或选型失败返回 1，输入错误返回 2，其余返回 0。
- dominant 列出对该组电流平方贡献最大的频点及相对端口电流的幅相比。balance_error_mw 为端口交流有功功率扣除电容和供电支路损耗的残差，应用于检查数值一致性。
- `--select` 读取 decap 的候选 counts、cost、max_parts、feed 与频带目标，覆盖固定 population。供电支路参与阻抗选型，是否参与后续分流仍由测点决定。
