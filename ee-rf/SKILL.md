---
name: ee-rf
description: 设计或审查无线收发芯片、模组、PCB 天线和射频馈线，分析 SigMF 二进制录制与复数 I/Q 采样、I/Q 幅相失配、镜像抑制 IRR、Welch 功率谱、发射信道功率、邻道泄漏比 ACLR、占用带宽 OBW、VNA 单端口校准、单端四端口串扰 NEXT/FEXT、时域串扰尖峰、动态串扰过阈偏移、探头负载与接收器噪声裕量、Touchstone 多端口无源性、互易性、S11、TDR 时域反射与阻抗异常定位、接收机双音互调、压缩余量、级联噪声系数与灵敏度、放大器小信号稳定性、换能功率增益、S2P 双端口级联插损、S21/S12 群时延、回波损耗、天线馈点去嵌、夹具去嵌入与 2xThru、Smith 圆图、匹配元件损耗与公差，制定 OTA 测试或排查装机后无线距离下降。适用于 Wi-Fi、BLE、Sub-GHz 等射频板级问题、openEMS 偶极子全波仿真。
---

# 射频布局、匹配与验证

先画出实际的信号路径，标出每段的端口、目标阻抗和测量面。只处理板上可控的部分。按型号和封装核对原厂设计，入口见 [厂商指南与应用边界](references/vendors.md)。处理未校准的单端口数据时，按 [单端口校准与独立验证](references/osl.md) 运行 scripts/osl.py，核对标准定义、独立件误差和导出状态。只有校准件参数时用 scripts/standard.py 生成 S1P 或在 model 中定义，先换算系数单位和单程延迟。重复接插时用 remates 分开检查单次偏差与连接间复反射差。测量面与天线之间存在已知馈线时，按 [天线馈点去嵌](references/feed.md) 运行 scripts/feed.py，检查测量误差界与回代残差，导出馈点 S1P。按 [匹配损耗与公差](references/match_loss.md) 运行 scripts/match_loss.py，分别核对回损、匹配元件耗散和负载净吸收功率。若具备去嵌误差报告，用 --feed-report 传递复反射误差圆盘，按 [测量误差与匹配裕量](references/match_bounds.md) 判定候选。使用 scripts/match.py 比较 S1P 理想匹配候选或排查实测异常时读 [测量与仿真](references/lab.md)。

已知单音时按 [I/Q 失配与镜像抑制](references/iq-balance.md) 运行 scripts/iq_balance.py，确认频偏正负、拟合残差和测量链误差界限。用 --calibration 和 --max-condition 对独立记录验证固定 I/Q 校正矩阵，保留校正前后 IRR、剩余偏置和频偏。按预定频偏表运行 scripts/iq_sweep.py，分列超限、缺测与待复核的绝对射频频率。用 --svg 比较校正前后镜像幅度和误差范围，检查频偏符号。用 ee-sim-verify 的 retest.py --iq 从项目报告导出单音复测清单。收到 SigMF 录制时按 [选段与标定](references/spectrum.md#读取-sigmf-二进制录制) 确认通道、采集段、零码、每码伏特数和量程端点。拿到连续复数样点时，按 [I/Q 电压到双边功率谱](references/spectrum.md#从-iq-电压得到双边功率谱) 运行 scripts/iq.py，先核对幅度约定、采样方向、等效噪声带宽及功率守恒。分析发射频谱时按 [信道功率与占用带宽](references/spectrum.md) 运行 scripts/spectrum.py。核对输入是每赫兹功率密度还是频格总功率，检查频格边界、缺测段和滤波器定义，分别记录两侧 ACLR 与等尾占用带宽。

比较接收机前端方案时按 [噪声与灵敏度预算](references/receiver.md) 运行 scripts/receiver.py，核对天线噪温、通道等效带宽、解调门限和各级附加噪声。按 [双音与压缩余量](references/blockers.md) 运行 scripts/blockers.py，复核带内互调及各级峰值，另测实机阻塞。比较器件和排列时按 [多工况联合筛选](references/frontend.md) 运行 scripts/frontend.py，检查固定组合能否在所有工况达标，并分别记录两项最差裕量。

按 [双向串扰测量](references/coupling.md) 运行 scripts/coupling.py，核对端口和驱动方向，分开报告耦合峰值、最差裕量与频点覆盖。用 scripts/modal_line.py 生成偶模和奇模参数已知的对照网络。

按 [受扰线时域电压](references/edge.md) 运行 scripts/edge.py，核对周期、开路激励、端接和带宽收敛，报告正负峰、越限时长与采样值。按 [接收器裕量](references/receiver_margin.md) 核对实际端接电容、探头影响及采样窗口内的高低电平。两线都翻转时按 [动态串扰](references/xtiming.md) 运行 scripts/xtiming.py，对比静止干扰源基线，扫描相对相位，核对过阈提前、推迟和多次穿越。拿到示波器双通道 CSV 后，按 [串扰时序测量](references/xtscope.md) 运行 scripts/xtscope.py，配对发端和收端边沿，核对通道时差、静止基线与四端口预测误差。

对无源连接器、线缆、滤波器和去嵌后的互连，按 [多端口无源性检查](references/passivity.md) 运行 scripts/passivity.py，比较逐端口功率、最坏相干激励与容差。按器件特性决定是否约束互易和无损。

检查放大器时按 [双端口稳定性](references/stability.md) 运行 scripts/stability.py。按项目最大频率间隔设置 --max-gap-hz 核对两端和中间缺口，按 coverage.proposed_hz 补测。核对偏置和线性区，检查带内外 K、|Δ|、双向 μ 与最差端接，已知两端失配范围时用 --source-max 与 --load-max 复核奇异端接，按 source_boundary 和 load_boundary 分别读出固定对端时的匹配要求，用 --svg 查看两端失配范围，黄色边界格按实际数值复算，两端同步变化时读 bounded.joint，不可同时套用单端临界值，分开记录裕量不足和已观测到的振荡。

有源端和负载端反射数据时按 [换能功率增益](references/transducer.md) 运行 scripts/transducer.py，记录参考面、源可用功率、端接增益变化和最低负载功率。

检查传输相位和波形失真时，按 [群时延与扫频孔径](references/group_delay.md) 运行 scripts/group_delay.py。要求独立的时延上界、幅度下限和相位误差界。用 --band-hz 指定通带实测边界，分别检查 --delay-range-ns 时延范围与 --max-ripple-ns 峰峰值上限。报告方向、孔径、最差窗口、峰峰值范围与无效频段。怀疑相位混叠时用 --rescan 对照包含原频点的加密扫描，保持相同孔径。

评估连接器、馈线和滤波器的组合损耗时，按 [双端口级联与失配](references/cascade.md) 运行 scripts/cascade.py。核对端口方向、测量面、阻抗和频点，分别报告插损、两端回波损耗与失配修正，区分采样与插值。

从含夹具的 S2P 提取器件时按 [夹具去嵌入](references/deembed.md) 运行 scripts/deembed.py。分开记录参考件来源、夹具方向、估计误差和回代残差。没有独立参考件时保留模型不确定性。

从 VNA 反射数据定位阻抗变化时按 [TDR 时域分析](references/tdr.md) 运行 scripts/tdr.py。排除插值补点，去嵌后从两端检查参考面移动。直流仅有上下界时用 --dc-range 复核全窗是否能同时满足容差。跨介质时用 --path-csv 和 --zero-error-ps 核对候选段。从另一端测量时加 --reverse-path，用 path_mm 比较同一坐标系下的位置。记录直流假设、窗函数、时间零点和速度因子，区分超限区间、最差点与实际结构位置。

需要运行 openEMS 条带偶极子示例或评估网格误差时，按 [FDTD 模型与验证](references/fdtd.md) 生成 S1P 和单频三维方向图，使用 scripts/pattern.py 复核球面积分并区分辐射效率和总效率。

## 选择审查路线

- **内置天线模组**。核对完整后缀、馈点方向与底板边界。套合天线净空图、各层覆铜、过孔、板材开槽和结构件。分别列出禁铜、禁器件、切板及机壳距离，核实辐射体之外的地连接。模组内部匹配不在底板上重复实现。
- **外接天线模组**。区分模组自带连接器和 RF 焊盘。前者检查线缆、接头和安装位置，后者还须审查底板传输线、连接器过渡和回流。多选天线路径逐支路核实未装件位置及残余开路枝节。
- **裸芯片**。沿 RF 引脚、平衡转换或芯片匹配与滤波、规定阻抗的馈线、天线调谐网络、辐射体逐段检查。核对封装、频段、发射模式、器件方向、焊盘和接地孔与参考设计的差异。不要把裸引脚直接当成 50 Ω 端口。
- **板载独立天线**。核对天线型号或印刷几何、板厚、净空、地板尺寸与短路点。比较整机与原评估板的不同，预留可分离的测量面。不同天线的地要求可能相反。

## 把证据转成决策

1. 从设计文件提取工作频段、实际叠层、目标阻抗、装配选项、板框及相邻噪声源。缺叠层时给出所需参数和待确认区段，仍可审查支路、跨缝及净空。截图看不到的层不判合格。
2. 分段标注传输线截面。用实际铜厚、线宽、介质厚度与频率相关介电常数、阻焊、侧地间距建模，区分微带和接地共面波导。对比板厂公差角点。检查参考面完整性，单独圈出原厂要求的局部挖空。对连接器、过孔和天线过渡用三维模型或试板验证。
3. 对每项发现给出位置、观测值、适用来源与条件、风险机理、最小修改和复测指标。按影响排序，保留原有布局和布线，除非任务明确要求修改。
4. 报告区分几何审查、电路预测、场仿真、传导实测与整机辐射实测。写明频段内最差点、样本和测试工况。门限取自产品要求或适用规范，缺失则报告数值与未决项。
