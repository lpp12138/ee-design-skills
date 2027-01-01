---
name: ee-power-emi
description: 设计或审查 DC/DC 电源布局、并联电容分流、直流热插拔过压与浪涌、输入电容纹波电流与 ESR 发热、Buck 电感选型、饱和电流、偏流与热态铜损、示波器磁链积分、PDN 去耦、多负载转移阻抗、错峰加载与卸载、VNA 双端口并联直通低阻抗测量、MLCC 直流偏压降容与反谐振、压降与瞬态，设计开关节点 RC 吸收支路，测量开关能量与探头时延，排查开关噪声、纹波、磁珠和输入滤波振荡、环路增益、波特图和相位裕量、共模差模耦合、多负载噪声源辨识、共模扼流圈四端口 S4P、差模滤波器插入损耗、LISN 共模与差模分离、传导及辐射发射问题。用于 power integrity、EMI/EMC 发射预检和仿真实测关联。
---

# 开关电源、供电网络与干扰定位

有逐点状态列时先按 [过载检查](references/prescan.md#接收机过载与状态列) 排除异常读数。怀疑接收机失真时，按 [内部衰减复扫](references/prescan.md#改变接收机内部衰减后复扫) 使用 scripts/prescan.py --attenuation-repeat，有独立噪底记录时加 --noise-floors 原扫噪底文件 复扫噪底文件，按衰减档位核对噪底余量，分别保留原扫余量、读数差和复测频点。

按问题选择分支。若已有工程，先从原理图、BOM、铜层、叠层、芯片手册和测试记录提取证据。只有网表时可推导电流路径，无法确认物理环路面积。审查默认保留原板，用户要求修改时再按指定范围编辑并比较修改前后。

1. 标出电源树、并发负载、工作模式、输入范围、开关频率与边沿。记录测点、地参考、规格来源及板版次。缺少数值时先给符号推导或标明假设的范围扫描。有输入电容支路波形时，按 [纹波电流与损耗](references/cap_current.md) 运行 scripts/cap_current.py，核对交流有效值、直流偏移与逐频 ESR 发热。对正电流连续导通的 Buck，按 [电感偏流与温升](references/inductor.md) 运行 scripts/inductor.py，核对增量电感曲线、峰值、有效值、附加损耗和热态电阻。拿到绕组端电压与支路电流时，按 [示波器电感测量](references/flux.md) 运行 scripts/flux.py，在相同电流区间核对升降段和偏流曲线。
2. 新设计或改板按 [设计与预算](references/design.md) 画换流路径，计算 DC 与 AC 余量，按 [去耦组合筛选](references/decap.md) 运行 scripts/decap.py，区分独立安装电感与共用路径，核对跨工况选型和加电容后的反谐振峰。测得电容组净电流或负载电流时，按 [并联电容分流](references/cap_share.md) 运行 scripts/cap_share.py，核对反谐振下的单颗纹波和发热。不同负载共用电源时按 [多端口转移阻抗](references/transfer.md) 运行 scripts/transfer.py，核对各自回流路径、同频扰动和相位假设。直流输入接入时按 [热插拔瞬态](references/hotplug.md) 运行 scripts/hotplug.py，比较阻尼前后的峰值电压、浪涌和电阻脉冲负荷。用 cases 与 candidates 复核同一组阻尼元件在不同线束、上升时间及降容条件下的最差裕量，检查是否存在全部通过的组合。若有线束前电源波形，用 source_trace 核查采样间隔和末端平台，逐点回读激励，避免重复计入线束阻抗。对输入跌落或回灌风险，核实上游吸收电流的能力和反向阻断状态，另设 reverse_a 与 negative_v 限值。若有任务时序，按 [多负载瞬态](references/burst.md) 运行 scripts/burst.py，检查相对延迟与抖动窗口，并与直接仿真对照。按 [并联直通测量](references/shunt.md) 运行 scripts/shunt.py，对比 S2P 与同工况支路模型，核对复数误差范围、拓扑残差和测量参考面。用 scripts/pdn.py 比较不同有效电容工况，再按 [阻抗峰与负载脉冲](references/pulse.md) 运行 scripts/pulse.py，用相同支路表核对加载跌落和卸载过冲。分别报告扫频目标与瞬态预算，检查步长收敛、热和布局。用实际器件对应封装的手册与评估板校对，不套用其他型号的电容值和分地方式。
3. 对环路增益扫频或 ngspice 网表，先按 [环路响应与裕量](references/loop.md) 确认通道极性，再用 scripts/loop.py 复核全部交越。示波器 CSV 按 [电源时域分析](references/rail.md) 分开检查阶跃建立和稳态纹波。双通道 LISN 同步波形按 [传导干扰分离](references/modes.md) 运行 scripts/modes.py，检查测量链相对增益、相位和残余泄漏。未知源阻抗时按 [多端接辨识](references/norton.md) 运行 scripts/norton.py，检查跨记录相位和独立端接预测误差，导出可用于四端口分析的频点。怀疑源内部存在模式转换时用 --coupled 拟合完整导纳矩阵，核对最弱激励方向，在同一独立端接上比较两种模型。对共模扼流圈按 [四端口分析](references/choke.md) 运行 scripts/choke.py，复用双通道直通相量，检查差共模转换和逐线裕量。改变端接时用 load_cases 保持诺顿激励一致，分开报告同端接插损、换端接前后变化和跨工况最差裕量。接收机 CSV 按 [EMI 预扫与复测](references/prescan.md) 逐行核对检波器、RBW 和驻留时间，应用校准表和分段限值。按计划核对频段端点和间隔，分别列出需补采的频点和缺失的修正资料。有同布置关机谱时用 --ambient 和 --ambient-headroom-db 核对背景，保留开机超限，注明无法归因的频点。用 --svg 标示峰值、背景缺点和预留，结合项目扫频计划核对未采样频段。纹波、振荡或频谱异常按 [实验与滤波](references/lab.md) 先复核测量，再构造“噪声源 → 耦合路径 → 受扰端”假设。若目标频点以差模为主，按 [差模插入损耗](references/insertion.md) 运行 scripts/insertion.py，对照 50 Ω 和实测端接下的衰减，导出各方案的源侧阻抗。输入滤波器与变换器按 [复阻抗交互](references/interaction.md) 运行 scripts/interaction.py，分别报告最小阻抗间隔和最接近 −1 的频点，核对电流方向和待加密区间。按 [RC 阻尼选型](references/damping.md) 运行 scripts/damping.py，跨工况核对有效容值、电阻耗散和电容纹波。仅比较源侧阻抗峰可运行 [ngspice 对照网表](assets/filter.cir)。
4. 开关边沿高频振铃按 [开关节点吸收支路](references/snubber.md) 记录并联已知电容前后的振铃频率，运行 scripts/snubber.py。已有示波器 CSV 时按 [波形提取与选窗](references/ringing.md) 运行 scripts/ringing.py，复核单模拟合残差和衰减率一致性，再筛选吸收支路。核对探头负载、拟合误差、双边超调与电阻功耗，再做 EMI 对照。用 [工作点与公差扫描](references/snubber-corners.md) 核对同一标称组合的最小电压及功耗裕量，分别记录两半周期的电阻脉冲能量。
5. 有独立电阻夹具波形时先用 scripts/probe_delay.py 测通道延迟和交点残差。对同步采集的 VDS、ID 按 [开关能量与时延](references/switching.md) 运行 scripts/switching.py，核对电流极性、固定积分窗、通道延迟和采样覆盖。若有前后零输入记录，用 zero 叠加两路零偏并复核功率预算。分开报告器件端口净能量与吸收电阻发热。
6. 交付时每条结论注明位号或网络、工况、证据位置、影响量级、建议、代价、复测方法和判据。按实测、仿真、估算与待证假设分开。注明模型遗漏和剩余风险，附使用的厂商链接及章节。仅有频谱截图时先定位可辨认的峰，不宣称合规。

例如，用户报告“加了输入滤波后 35 kHz 啸叫”，优先核对滤波谐振、轻载跳脉冲及控制环路，分别以阻尼、负载扫描和环路测量区分。不要凭频率接近就断定原因。
