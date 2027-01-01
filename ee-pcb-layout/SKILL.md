---
name: ee-pcb-layout
description: 规划或审查 PCB 布局布线、层叠与阻抗、TDR 阻抗测试券、KiCad 多负载直流压降、铺铜平面与支路分流、微带线和 GCPW 公差、混合信号分区、回流、差分对、串扰、源端串联匹配与电阻位置、传输线反射、S2P 通道眼图、S4P 差分眼图与共模电压、玻纤编织与拼板角度、差分对偏斜与离散延迟选档、码间串扰、NRZ 眼图、源同步 SDR/DDR 选通、建立保持时间和高速信号完整性。适用于 SPI 四种模式与时序检查、I²C 上拉选型与波形分析、USB、DDR、时钟、Pierce 晶振负载电容、频偏与起振裕量、ADC 等接口的约束制定、审板与 SI 验证。Use for PCB placement, routing and signal integrity reviews.
---

# 从端点约束到实际走线

按任务选择 [厂商教程和案例](references/guide.md) 中的相关段落。已有板先确认版本、单位、坐标原点、网络名、叠层顺序和锁定对象。仅审查时保留原设计。只有截图时标注可见层和遮挡，不能凭顶层截图断定相邻参考层完整。缺叠层时仍可检查拓扑、相对位置、分支、明显不对称，并列出无法定量的项。

低有效片选 SPI 按 [接收端时序](references/spi.md) 运行 scripts/spi.py，核对模式、每帧边沿数、片选参考沿与帧间空闲、时钟脉宽和周期、最差数据建立保持裕量。已知完整事务时用 expected_frames 逐帧核对位串和通配位，分别报告内容差异和电气违规。断档或残帧时保留完整窗口的电气违规，暂停整段序列对齐。用 --svg 导出采样窗口图，--frame 按 1 起始帧号定位。

## 设计顺序

1. 从具体料号、封装、接口代际和方向查数据手册、勘误和布板指南。按引脚到引脚建表，记录驱动强度、最快边沿、走线阻抗及容差、时延差、损耗、负载与端接、测量平面和来源章节。区分强制限值、建议、假设和未知。时钟频率低也可能有快边沿。
2. 固定结构件、连接器与禁布区，先试排端点及扇出通道。按信号和回流方向放接口保护、端接、时钟、去耦、参考源。标出开关电流路径和敏感模拟输入，避免共享狭窄回流通道。预留测试通路并计入测试焊盘支节。
3. 用板厂实际压合介厚、成品铜厚、介电参数、阻焊、蚀刻及公差确定每层参考面。用二维场求解器扫线宽、对内间距、侧铜间隙与工艺角，输出各层阻抗范围及可制造几何。局部焊盘、换层、连接器另建模型。将已确认值写入 EDA 网络类，检查规则优先级和实际命中对象。
4. 沿端点逐段叠加相邻铜层，复核覆铜重铺后的槽、反焊盘连片、平面边缘及返回路径。逐个记录换层前后参考网络、返回过孔、残桩及邻近耦合。差分对同时检查两线局部对称和电气时延。优先消除分支、绕行和长并行，再调长。
5. 对批准的修改比较前后器件位姿与布线差异。重铺后跑全项 DRC、未连接检查及原理图网络核对，记录豁免。检查最终制板层、钻孔和阻抗表一致性。单独汇报 SI 模型结果及实测状态。

等长差分对仍有偏斜或需要选拼板角时，按 [玻纤编织与偏斜](references/weave.md) 运行 scripts/weave.py，分开记录固定差和板位变化。有 KiCad 板文件时用 scripts/kicad_weave.py 读取指定路径，核对分支和未选路径。跨层时按层提供线宽和布纹参数，按实际进出层给出过孔延时，封装固定差只计一次。已知拼板旋转公差时用 --angle-tolerance-deg 搜索区间峰值，核对界差和未确定的候选。用 pairs 为多对联合选角，仅采用所有线对共同通过的方向。用 --svg 导出裕量图。针对 KiCad 试片复算时用 --board 指定板图，按需用 --layer 和 --pair 选择校准对象。拿到错位试片数据时用 scripts/weave_fit.py 拟合两向幅度，核对留出误差和重算后的偏斜裕量。

当发送端可分别调整两腿时，按 [差分延迟选档](references/deskew.md) 运行 scripts/deskew.py。固定接收时钟，按同一控制码在各工况下的实际延迟比较，保留无解与最差裕量。

对单端四端口数据按 [差分接收波形](references/differential.md) 配置 scripts/channel.py。核对端口次序、源偏斜和跨线端接，同时检查差分采样窗口、共模范围和单腿电压。

已有实测或提取的两端口时按 [通道眼图](references/channel.md) 运行 scripts/channel.py。记录参考面与 DC 来源，核对端接和频率网格，比较截短频带对接收电压的影响。

评估单驱动单接收走线时按 [源端串联匹配](references/termination.md) 运行 scripts/termination.py。固定接收参考，按驱动与线参数、电阻公差扫描，分别检查接收端峰值和采样窗口。若电阻与驱动引脚之间有走线，按 [电阻放置](references/placement.md) 运行 scripts/placement.py，保留前段延时，比较只改位置和同时改阻值的结果。存在 KiCad 板文件时按 [串联电阻走线提取](references/series-route.md) 运行 scripts/series_route.py，核对收发焊盘与电阻两端网络，再用逐层线长与过孔延时复算。

采集到转发时钟时按 [源同步接收时序](references/strobe.md) 运行 scripts/strobe.py。逐位检查多条数据线，分开报告最差建立、保持和电压裕量，再核查公共采样延迟与通道偏斜。

按 [接收端眼图](references/eye.md) 运行 scripts/eye.py，先核对参考时钟、已知码型与采集缺口，再检查采样中心和完整建立保持窗口，记录最差位编号及对应波形。

按 [Pierce 晶体负载与起振](references/crystal.md) 运行 scripts/crystal.py。区分每端对地寄生、跨端耦合和晶体静电容。核对驱动档参数的定义，报告已装电容和候选值的最差频偏与起振裕量，再安排实板冷启动及驱动功率测量。

按 [多负载直流压降](references/irdrop.md) 运行 scripts/irdrop.py，分别核对各负载供电预算和高损耗线段。已知散热条件时按 [走线稳态自热](references/thermal.md) 对比冷、热压降和分流，注明热阻来源及收敛情况。有稳态测量数据时按 [校准热阻](references/thermal-fit.md) 运行 scripts/thermal_fit.py，检查独立工况误差及各段功率外推。单层铺铜按 [铜面压降图](references/sheet.md) 运行 scripts/sheet.py，复核接触区、开槽和网格加密变化。多层同网铺铜通过过孔连接时，按 [跨层压降与分流](references/bridge.md) 运行 scripts/bridge.py，同时核对各孔电流和总损耗。检查铜温、并发电流及过孔假设，另计回流和连接器损耗。

验证 I²C 时按照 [上拉角点与示波器验证](references/i2c.md) 运行 scripts/i2c.py。区分 SCL 和 SDA，分别记录模块并联上拉、最弱灌电流能力、负载及探头电容。有漏电规格时给出 vdd_min_v 和每线 leakage 双向上界，核对高电平裕量、灌电流余量和上升时间。将模型预测和捕获边沿分开报告。按采样计划设置 --max-gap-ns，检查稳定平台和边沿中的缺口，禁止跨段计时。采集连续时钟后加 --clock，分别核对最短高电平、最短低电平和最快周期，并定位最差脉冲。用 --data-setup 核查 SDA 建立时间，结合最差时间戳复查原波形，分开报告稳定脉冲、疑似起停与采样中断。用 --data-hold-ns 0 检查 SCL 下降与 SDA 离开有效电平的先后顺序。器件有更严格的外部保持要求时按其门限和下限复核。用 --decode 查看普通 7 位地址、重复 START 和各字节应答，区分地址无应答、写入无应答与读末位 NACK。已有寄存器测试计划时用 --expect 按顺序检查地址、方向、数据与应答。仅对有依据的可变读回字段使用掩码。

已有等宽对称走线的奇偶模参数时，用 scripts/coupled.py [复核近端和远端串扰](references/crosstalk.md#用-ngspice-复核近端和远端串扰)。按干扰源侧确认两个近端，核对提取模型的截面、参考面和单位，分别报告 NEXT、FEXT 有符号峰值、裕量和[超限持续时间](references/crosstalk.md#读出超限时间与脉冲极性)。观察窗末端仍越界时延长仿真。用 --sweep [联合扫描边沿和源阻抗](references/crosstalk.md#联合扫描边沿和源阻抗)，同时核对干扰线远端的采样电压。已知建立、保持和峰值抖动时，[检查整个采样窗口](references/crosstalk.md#检查整个采样窗口)，区分电压达标区间与串扰预算。用 fall_ps 和 aggressor_low_max_v [联合验证双边沿](references/crosstalk.md#同时验证上升沿和下降沿)，复核高、低电平允许采样时刻的交集。推荐外加阻值前，用 series_ohm [检查上下拉差异及电阻公差](references/crosstalk.md#选择外加串联电阻并检查公差)，分别列出总阻抗和标称外加阻值。已知驱动引脚至耦合区的走线参数时，用 feed [比较串联电阻的位置](references/crosstalk.md#比较串联电阻的位置)，避免重复计算耦合段。对已布线板，用 feed.route [从 KiCad 自动提取电阻位置](references/crosstalk.md#从-kicad-自动提取电阻位置)，复核近端方向并[区分耦合区出口与接收焊盘](references/crosstalk.md#区分耦合区出口和接收焊盘)。需要在受扰线焊盘判定 NEXT 和 FEXT 时，指定 victim_route [提取受扰线两端](references/crosstalk.md#受扰线两端的焊盘噪声)，核对边界与焊盘电压。用 input_pf 描述原板负载，另用 --probe [对比探头接入前后](references/crosstalk.md#接收器电容和探头负载)，按未接探头的结果判定。接地引线不可忽略时，[区分焊盘和探头两端电压](references/crosstalk.md#探头接地回路与测点电压)，逐点相减后再求峰值。缺少模态参数时保留为几何筛查。

用 [示波器采样模型](references/crosstalk.md#示波器采样会漏掉多少串扰) 检查带宽和采样相位造成的漏判。分别报告焊盘、探头两端、滤波和采样峰值。用 phase_coverage 区分有样本但未越限和记录过短未采到样本的相位范围。对可重复波形，用 max_acquisitions [选择采集次数和相位偏移](references/crosstalk.md#为重复波形选择采集次数和相位偏移)。已知每次采集的偏移误差上界时，用 offset_error_ps 复核推荐次数，单列无法保护的工况。仪器有离散步进时，设置 offset_step_ps 并按 offsets_ps 的实际偏移采集。刻度较少时用 exhaustive [搜索离散偏移组合](references/crosstalk.md#搜索离散偏移组合)。

检查时钟与敏感线的并行长度时，按 [串扰筛查](references/crosstalk.md) 运行 scripts/crosstalk.py。走线略有夹角时用 --max-angle-deg [检查局部净距](references/crosstalk.md#近似平行走线的局部净距)，区分受扰线长度与邻线垂足坐标。需要计入线端圆头或大角度接近时另设 --max-near-mm [检查全角度邻近长度](references/crosstalk.md#包含圆头和任意夹角的邻近长度)，与并行预算分别报告。可加 --include-vias 计入[邻网过孔](references/crosstalk.md#邻网过孔的影响范围)，用 --include-pads 核对[邻网焊盘与扇出区](references/crosstalk.md#邻网焊盘与扇出区)。用 [exclusive_mm](references/crosstalk.md#定位具体焊盘和过孔) 区分独占与重复覆盖。对多个干扰网络重复指定 --aggressor，按[重叠区间](references/crosstalk.md#多条干扰线的重叠区间)复核累计长度与多网最长连续区间。用 --svg 与 --csv [从分层图定位到 KiCad 坐标](references/crosstalk.md#从分层图定位到-kicad-坐标)，只累加 section 行复算受扰线总长。报告铜层、净距、连续区间及遗漏的几何类型，结合驱动端和接收端位置安排近端与远端验证。

需要估算单端线宽、阻抗公差、板厂联合工况和群延时时，按 [控阻截面与制造角点](references/impedance.md) 运行 scripts/impedance.py。核对成品最小尺寸，只有 recommended 非空时才给出满足所列约束的候选。审查 KiCad 跨缝时按 [检查参考铜覆盖](references/guide.md#检查参考铜覆盖) 用 scripts/return_path.py 导出缺口坐标和 SVG。用 --detour 拼接跨段缺口并区分同层绕行和填充分离，按 fragments 复核原始走线，按 blocked_joins 检查焊盘和过孔附近的接点，model 为 envelope 时复核实际铜形。信号换层时按 [核对换层回流过孔](references/guide.md#核对换层回流过孔) 用 scripts/stitch.py 检查同网参考层，结合原生 DRC 排除孤岛。按 [过孔残桩与背钻](references/stubs.md) 用 scripts/stubs.py 提取未用孔段，对照板厂层深和误差上界估计首次陷波。板厂给出控深能力后，用 scripts/backdrill.py 核对指定通孔的共同深度窗口、步进和最差残桩，保留原板判定。用 --radial 分开核对去净孔壁和邻铜间隙，检查 unresolved 后再交板厂复核。提供刀具清单时按[共用刀径选型](references/stubs.md#从板厂刀具清单选择共用刀径)逐刀核对偏移、控深和深度步进。查看 joint_options 与 recommended_tool，刀号为空时只报告原因。需要按频率门限选型时按[背钻后的陷波复算](references/stubs.md#把陷波门限加入背钻选型)设置 --notch-extra-mm，检查未加工孔端与缺失网络。差分对有残桩差要求时用 [max_pair_delta_mm](references/stubs.md#检查差分对的残桩长度差) 检查共深度工艺和同板切片。需要估计残桩不对称影响时按[开路支节四端口模型](references/stubs.md#从配对切片估计模式转换)运行 scripts/stub_pair.py，声明极性、频带、介电常数、支节阻抗及模型限制。用 --export-case worst 复核最大模式转换对应的固定长度，注明频率网格限制。用 --band-tol-db 检查频点间峰值，记录 band 上下界和收敛状态。跨工具复跑时用 ee-sim-verify 的 assets/backdrill-project.json。取得生产记录后用 --run-record 锁定实际刀号和深度，核对样板编号。拿到[切片记录](references/stubs.md#核对背钻切片记录)后用 --sections 和逐板 --sample 核对规格、测量区间及模型偏差。需要检查理想支节近似时，用 scripts/stub_em.py 对比屏蔽结构的直通、两种长度与两档网格，单独说明与目标板的几何差异。需要级联时用 --touchstone 导出双向激励的 S2P，并检查复数互易误差、功率守恒和参考面。需要提取时延路径时按 [路径提取](references/guide.md#从-kicad-提取路径) 运行 scripts/kicad_routes.py。已有走线分段数据时，按 [分层时延工具](references/guide.md#使用分层时延工具) 运行 scripts/delay.py，区分差分对偏差、组内跨度与相对选通信号偏差。

收到板厂波形后，按 [批量判读 TDR 测试券](references/impedance.md#批量判读-tdr-测试券) 运行 scripts/coupon.py。保留约定的判定规则，分别汇报极值、时间均值和缺测记录。已有测量不确定度时按约定区间复核边界，分开标记明确超限和待判定项。

## 交付

每条发现写出网络和端点、层及坐标或截图定位、可复核现象、违反的约束或推定机理、最小改动、复测方法与判据。按已违反规格、需仿真判断、缺资料分组。提供验证用例和实际结果，保留最差工况与裕量。未经运行的工具标为计划。几何 DRC 通过不能证明眼图、时序或 EMC 合格。
