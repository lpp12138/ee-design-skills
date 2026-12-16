# 单端口 VNA 校准与独立验证

校准面选在接头或探针尖端。参考 [Keysight E5063A 单端口校准](https://helpfiles.keysight.com/csg/e5063a/measurement/calibration/basic_calibrations/1_port_calibration_reflection_test.htm)，用开路、短路和负载求出方向性、源匹配及反射跟踪误差。仪器已经在目标面完成校准时，直接使用已校准的测量结果。重复套用同一组系数会引入误差。

## 准备测量

1. 固定线缆、测量端口、参考阻抗、扫频点、输出功率和接收设置。逐件记录未校准的复反射 S1P。选择与实际接头、性别和校准件型号匹配的标准定义。延迟、开路边缘电容和短路电感可能使反射偏离理想 ±1。
2. [配置文件](../assets/osl/plan.json)的 standards 至少三组。每组 ideal 填该件在校准面处的已知 S1P，measured 填原始测量。可添加其他已知标准参与最小二乘拟合。另在 checks 提供未参与拟合的已知验证件及独立测量，至少一组。顶层 measured 填待测件原始记录。文件路径相对配置文件。所有文件必须采用相同频点和相同正实参考阻抗，不插值。
3. 先按测量计划确定独立件的复反射绝对误差门限 max_error 及待测件回损下限 min_rl_db。一次测量只能说明当前接头和当前设置。重新连接、线缆弯折或环境变化后应复测验证件。

## 运行与复核

在本技能目录运行。第二条命令使用第一条报告中的 exported 文件。每次测量选择独立输出名，校准失败时不会覆盖原有导出。

```sh
uv run scripts/osl.py assets/osl/plan.json --export corrected.s1p
uv run scripts/feed.py corrected.s1p assets/feed.s2p --error 0.01 --min-rl-db 10
```

对每个频点，令标准定义为 g、测量值为 m，方向性为 D、源匹配为 S、反射跟踪为 T。采用 [scikit-rf OnePort 所述三项模型](https://scikit-rf.readthedocs.io/en/latest/api/calibration/generated/skrf.calibration.calibration.OnePort.html)。

```text
m = D + T·g / (1 − S·g)
[g, 1, g·m] · [T − D·S, D, S]ᵀ = m
g = (m − D) / (T + S·(m − D))
```

逐频点用复数最小二乘解第二式，再按第三式还原独立件及待测件。max_fit_error 是拟合标准回代时的最大复数距离。恰好三件时回代误差可能接近零，仍需查看独立件 max_check_error。后者使用 |g还原−g定义|，能识别幅度相同但相位不符的情况。该值没有覆盖所有可能负载，不能直接当作后续去嵌的误差上界。应另外评估仪器、标准件模型及连接重复性。

- condition 是上述矩阵的二范数条件数。max_condition 默认 1e8，作为可调数值诊断阈值。若秩不足或条件数过高，检查标准件反射是否过于接近，改用分布更广的标准件。反演分母退化也会留下未确认频点。
- 独立验证失败返回 1，该频点不参与待测件判定。待测件回损低于要求也返回 1，但若所有频点校准有效，仍可导出校准数据。仅存在未确认频点返回 3，输入错误返回 2，全部通过返回 0。任何频点缺少有效校准时 exported 为空，已确认的超限优先保留。
- 示例在 2.40、2.45、2.50 GHz 使用非理想合成标准。原始读数的最差回损为 8.57 dB，校准面为 11.13 dB。再按[馈线去嵌](feed.md)移到天线馈点后为 5.77 dB，因此第二条命令按预期返回 1。此处 0.01 是独立假设的测量误差半径。这组结果无法说明天线辐射效率或真实性能。
