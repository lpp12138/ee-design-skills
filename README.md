# EE Design Skills

五个可独立使用的中文 Codex 技能，面向从原理图和 PCB 评审到台架验证的硬件开发。每个技能的 references 目录给出适用条件、原厂教程链接和可复核案例。

| 技能 | 典型问题 | 参考与实验 |
| --- | --- | --- |
| [ee-pcb-layout](ee-pcb-layout/SKILL.md) | 差分对等长后为什么还有共模？如何分配 DDR 时序预算？ | [TI、Cadence、ADI 的层叠与高速设计方法](ee-pcb-layout/references/guide.md) · [微带与 GCPW 控阻、成品尺寸与联合工况](ee-pcb-layout/references/impedance.md) · [TDR 测试券判读](ee-pcb-layout/references/impedance.md#批量判读-tdr-测试券) |
| [ee-power-emi](ee-power-emi/SKILL.md) | Buck 热回路在哪里？加输入滤波器后为何振荡？ | [设计依据](ee-power-emi/references/design.md) · [阻尼实验与预扫](ee-power-emi/references/lab.md) |
| [ee-rf](ee-rf/SKILL.md) | 模组净空如何留？装壳后 S11 改善但距离下降怎么办？ | [参考设计](ee-rf/references/vendors.md) · [VNA、匹配候选计算与 OTA](ee-rf/references/lab.md) |
| [ee-analog-precision](ee-analog-precision/SKILL.md) | ADC 切换通道后首个采样偏高，如何区分建立误差和干扰？ | [误差预算与对照实验](ee-analog-precision/references/bench.md) |
| [ee-sim-verify](ee-sim-verify/SKILL.md) | 如何用网表、双端口及四端口 Touchstone、扫描数据做量化复查？ | [命令和工具选择](ee-sim-verify/references/tools.md) · [混合模和群延时](ee-sim-verify/references/mixed.md) |

## 安装

在 macOS 或 Linux 上保留本地仓库。只阅读教程可直接打开上表链接。

```sh
git clone --branch feature/measurement-tools https://github.com/lpp12138/ee-design-skills.git
cd ee-design-skills
make install
```

安装将技能目录软链接到 Codex 的 skills 目录，默认 ~/.codex/skills。重复安装会刷新同名软链接，保留已有实体目录。新开会话后可用自然语言或明确指定技能。例如：

> 用 $ee-pcb-layout 和 $ee-power-emi 检查附件中的四层板。按位号和网络标出开关回路、跨缝及回流问题，给出最小修改和复测方法，保留原布局。

> 用 $ee-rf 和 $ee-sim-verify 对比两份装壳前后的 s1p，在 2.40 至 2.48 GHz 报最差点和采样间距，解释还需要哪些 OTA 数据。

## 复现实验

需要 Python 3、[uv](https://docs.astral.sh/uv/) 和 [ngspice](https://ngspice.sourceforge.io/)。首次执行时 uv 获取 Python 依赖。macOS 可用 Homebrew 安装。

```sh
brew install uv ngspice
make test
uv run ee-sim-verify/scripts/check.py spice ee-sim-verify/assets/pdn.cir
```

回归测试覆盖传输线、PDN、RC 建立、输入滤波阻尼、S11、频段越界与 EMI 超限。最后一条命令的示例网络在约 11.09 MHz 出现约 0.487 Ω 峰值。没有产品阈值时返回 unrated。make clean 仅清理仓库的 Python 测试缓存。仿真临时文件在每次正常运行结束时自动清理。

`make test` 会跑完各组并在标准输出生成 JSON，记录测试数、耗时、跳过原因及失败用例。本地可用 `TEST_JOBS=3 make test` 并行运行测试组。完整本地验证用 `make verify`，包括 KiCad 原生 DRC 与重铺、openEMS 双网格和方向图复核。支持在本地 Linux 虚拟机中追加回归。见 [本地验证说明](tools/README.md)。

示例采用理想模型和合成数据。可直接从 [KiCad 板文件提取走线延时](ee-pcb-layout/references/guide.md#从-kicad-提取路径)，无需本机安装 KiCad。原生 DRC、Cadence 和 openEMS 需另备工具及工程数据。实际设计还需板厂叠层、器件模型和测量证据。

## 核对过孔分流

[多层铜面与孔壁模型](ee-pcb-layout/references/bridge.md) 从 KiCad 过孔和同网填充构建层间连接。2 A 对称测试板的两枚过孔各分担约 1 A，跨层总压降约 2.514 mV。改变孔铜或中间层取电后，逐段检查分流与功耗。

## 仿真源端串联匹配

[KiCad 串联电阻走线仿真](ee-pcb-layout/references/series-route.md) 从驱动器、电阻与接收器焊盘追踪两条网络，分别计算分层线长和过孔延时，再调用 ngspice 验证实际放置位置。

[源端电阻位置](ee-pcb-layout/references/placement.md) 将走线按串联电阻位置分段，固定接收时钟，对比改位置和同时改阻值的效果。示例说明采样窗口通过时峰值仍可能超限。

[源端电阻选型](ee-pcb-layout/references/termination.md) 用 ngspice 传输线模型扫描驱动、走线、负载和电阻公差，导出网表、两端波形和接收眼图。示例中 39 Ω 在标称阻值下通过，计入 1% 公差后采样窗口超限。

[从 S2P 重建通道眼图](ee-pcb-layout/references/channel.md) 将完整两端口、源阻抗和接收端 RC 负载合并，计算周期码型的接收波形，并用独立 ngspice 电路复核。

[S4P 差分接收分析](ee-pcb-layout/references/differential.md) 联立求解两腿和跨线端接。示例的差分电平裕量为 +248 mV，共模却超出示例范围 101 mV。

[玻纤编织与差分偏斜](ee-pcb-layout/references/weave.md) 用实际中心线折线和试片参数估计等长线对的偏斜范围，比较不同拼板角度。可直接[读取 KiCad 路径](ee-pcb-layout/references/weave.md#从-kicad-读取实际中心线)，核对分支、跨层过孔和圆弧误差。已知[拼板旋转公差](ee-pcb-layout/references/weave.md#拼板角度公差与区间内峰值)时可搜索区间内部的峰值。[整板联合选角](ee-pcb-layout/references/weave.md#为多组差分对选择同一拼板角度)比较多对的最小裕量，列出各方向的超限项。查看[裕量图](ee-pcb-layout/assets/weave-panel.svg)或[按铜层复算](ee-pcb-layout/references/weave.md#让校准参数进入指定线对或铜层)。用[双轴试片校准](ee-pcb-layout/references/weave.md#用独立试片验证时延变化幅度)独立检查留出误差，再复算已装偏斜裕量。

[差分偏斜与延迟选档](ee-pcb-layout/references/deskew.md) 按各工况实际延迟比较同一个控制码。示例中 P3 只在部分工况通过，P5 跨工况最小裕量约 49 mV。

## 从示波器 CSV 检查 NRZ 眼图

[接收端眼图示例](ee-pcb-layout/references/eye.md) 用已知码型折叠波形，导出 SVG 并检查完整建立保持窗口。1 Gb/s 示例在采样中心仍有 257 mV 裕量，建立时间却短了 42.7 ps。

[源同步 SDR/DDR 测量](ee-pcb-layout/references/strobe.md) 按同一次采集中的时钟交越逐位验证多条数据线。示例最差建立和保持分属两条线，按 1 ps 步进扫描，公共采样延迟的可用范围为 43 至 238 ps。

## 选择晶振负载电容

[晶振布局与起振算例](ee-pcb-layout/references/crystal.md) 将引脚、走线和跨端寄生计入负载，用 ngspice 对照谐振频率与小信号负阻。16 MHz 示例里两颗 22 pF 的最差频偏为 −50.77 ppm。换用两颗 21 pF 后满足示例预算，估算起振比值仅为 5.08，需要实板复核。

## 核对 SPI 接收时序

[SPI 四种模式](ee-pcb-layout/references/spi.md) 按片选分帧，在接收端示波器记录中定位最差建立与保持裕量，并检查片选空闲时间、时钟脉宽和采样周期。可按预期位串和通配位核对多帧数据，用 `--svg` 查看采样窗口与违规位置。[工程示例](ee-sim-verify/assets/spi.json) 的 1010 全部符合预期，第一位仍有 1.5 ns 建立时间缺口。

## 比较 I²C 上拉预测与示波器边沿

[选型与波形示例](ee-pcb-layout/references/i2c.md) 演示如何合并模块上的两颗 4.7 kΩ 上拉，计算公差和总线电容角点，再测量 SCL、SDA。示例 SDA 最慢预测值为 292.7 ns，合成采样为 350 ns，超过快速模式上限 50 ns。加入 40 µA 流出漏电后，最慢预测值升至 315.1 ns，见[漏电角点与 ngspice 对照](ee-pcb-layout/references/i2c.md#把漏电流计入阻值窗口)。另一个示例用 `--clock` 定位到 400 kHz 时钟里仅持续 500 ns 的高电平。使用 [--max-gap-ns](ee-pcb-layout/references/i2c.md#排除跨采样缺口的假周期) 可排除跨采样缺口的假周期。

[数据建立时间示例](ee-pcb-layout/references/i2c.md#测量数据建立时间) 的时钟周期和脉宽均合格，SDA 建立时间却只有 75 ns，比 Fm 要求少 25 ns。[保持时间示例](ee-pcb-layout/references/i2c.md#测量数据保持时间) 演示如何定位 SCL 尚未降到低门限时就已变化的 SDA。

[组合读取示例](ee-pcb-layout/references/i2c.md#从采样波形解码组合读取) 从双通道波形解出 0x50 写入 0x12、重复 START 和读回 0x5A，分别核对地址应答、写入应答和读末位 NACK。用[寄存器读回比对](ee-pcb-layout/references/i2c.md#按预期事务核对寄存器读回)检查应答正常但地址或数据错误的情况。

## 从 KiCad 走线估算多负载压降

[走线稳态自热](ee-pcb-layout/references/thermal.md) 迭代计算铜温、电阻和分流。示例中 TP3 的压降从 12.638 mV 升到 12.894 mV，超过 12.8 mV 的示例预算。热阻为假设值。可通过 [稳态测量校准](ee-pcb-layout/references/thermal-fit.md) 从 CSV 拟合热阻，用独立工况检查温度误差，再将结果直接用于压降求解。

[双层供电板示例](ee-pcb-layout/references/irdrop.md) 计算共用主干、分支、圆弧和过孔的分流与电阻损耗，并导出 ngspice 网表。示例中 TP3 在 70 °C 时压降约 14.01 mV，比预算高 2.01 mV。该工具适用于走线网络。

[单层铜面求解](ee-pcb-layout/references/sheet.md) 读取 KiCad 已保存的铺铜。下图为 2 A 通过开槽地平面时的压降分布，白色轮廓表示假设的理想接触区。相同条件下，无槽铜面压降约 1.19 mV，开槽后约 1.94 mV。

![开槽铜面静态压降分布](ee-pcb-layout/assets/sheet.svg)

## 查找被走线分段掩盖的串扰风险

[用 KiCad 并行段跑 ngspice 串扰仿真](ee-pcb-layout/references/crosstalk.md#用-ngspice-复核近端和远端串扰)。从板上读取长度，结合外部提供的奇偶模阻抗、单位长度延时和四端电阻，分别核对 NEXT、FEXT 峰值与预算。在[双端波形图](ee-pcb-layout/assets/coupled-wave.svg)中定位正负脉冲，按端口导出起止时刻、峰值和持续时间。[扫描源阻抗与边沿速度](ee-pcb-layout/references/crosstalk.md#联合扫描边沿和源阻抗)时，同时检查干扰线远端采样电压。把建立、保持和抖动计入[采样窗口](ee-pcb-layout/references/crosstalk.md#检查整个采样窗口)，找出单点通过但窗口边缘低于阈值的工况。加入[下降沿和低电平约束](ee-pcb-layout/references/crosstalk.md#同时验证上升沿和下降沿)后，可求出两种方向都能满足电压要求的采样区间。选用[外加串联电阻](ee-pcb-layout/references/crosstalk.md#选择外加串联电阻并检查公差)时，可分别配置上拉、下拉阻抗和电阻公差，并在总线长不变时[比较不同电阻位置](ee-pcb-layout/references/crosstalk.md#比较串联电阻的位置)的引脚电压和双端串扰。已有 KiCad 布线时，可按位号和焊盘号[自动提取电阻位置及耦合区前后的走线长度](ee-pcb-layout/references/crosstalk.md#从-kicad-自动提取电阻位置)，在[接收焊盘波形](ee-pcb-layout/assets/coupled-tail.svg)上检查采样窗口。可将[受扰线两端的焊盘电压](ee-pcb-layout/assets/coupled-pads.svg)与耦合边界波形叠加，检查失配反射。[输入电容和探头对照仿真](ee-pcb-layout/references/crosstalk.md#接收器电容和探头负载)能找出接探头后消失或新增的超限。用[接地回路波形图](ee-pcb-layout/assets/coupled-ground.svg)区分焊盘、地端与探头两端的电压。

[模拟示波器采样](ee-pcb-layout/references/crosstalk.md#示波器采样会漏掉多少串扰) 可比较不同带宽和采样相位下的读数，定位窄脉冲漏检。

[同层并行筛查](ee-pcb-layout/references/crosstalk.md) 合并 KiCad 中反向绘制或拆分的直线。示例板上每段都短于 8 mm，但 CLK 与 SENSE 在 0.4 mm 铜边净距下连续并行了 13.2 mm。报告可直接定位两条线的起止坐标。对[斜向靠近的走线](ee-pcb-layout/references/crosstalk.md#近似平行走线的局部净距)可按夹角和净距截取局部区间，也可单独核对[含端点圆头的全角度邻近长度](ee-pcb-layout/references/crosstalk.md#包含圆头和任意夹角的邻近长度)，并按[过孔跨层范围](ee-pcb-layout/references/crosstalk.md#邻网过孔的影响范围)计入邻网过孔盘。扇出区可同时检查[旋转焊盘与受扰线的净距](ee-pcb-layout/references/crosstalk.md#邻网焊盘与扇出区)，并从[分层图](ee-pcb-layout/assets/crosstalk-lands.svg)查到具体位号、脚号和独占覆盖长度。[多条干扰线筛查](ee-pcb-layout/references/crosstalk.md#多条干扰线的重叠区间)可按受扰走线去重，定位多网共同并行的区间。用[分层走线图](ee-pcb-layout/assets/crosstalk-multi.svg)和[坐标复核表](ee-pcb-layout/references/crosstalk.md#从分层图定位到-kicad-坐标)查找对应铜段。

## 核对信号换层时的回流路径

[过孔残桩示例](ee-pcb-layout/references/stubs.md) 从 KiCad 走线端点提取未用孔段。1.4 mm 开路残桩在 ngspice 理想传输线模型中产生 26.767 GHz 陷波，计入制造和介电参数余量后估计下界为 24.614 GHz。[背钻控深示例](ee-pcb-layout/references/stubs.md#核对背钻深度窗口) 计算同侧多孔共用的深度范围，区分公差冲突和设备步进不匹配。[径向检查](ee-pcb-layout/references/stubs.md#检查背钻刀径和邻铜) 逐层列出背钻可能碰到的焊盘、过孔、走线和铺铜。还可从[板厂刀具清单](ee-pcb-layout/assets/backdrill-tools.json)中按所有选孔的最坏余量筛选共用刀径，并按[各刀具的工艺能力](ee-pcb-layout/assets/backdrill-process.json)分别复算控深窗口。[按陷波门限选型](ee-pcb-layout/references/stubs.md#把陷波门限加入背钻选型) 会保留未加工孔端，列出加工前后最差频率。[切片回读](ee-pcb-layout/references/stubs.md#核对背钻切片记录) 按样板和孔端核对残桩、测量不确定度及漏测项，也支持按[生产记录](ee-pcb-layout/references/stubs.md#按生产记录复算)复核实际刀号和深度设置。[差分对残桩](ee-pcb-layout/references/stubs.md#检查差分对的残桩长度差) 支持按同板切片比较两孔的长度差。[四端口支节模型](ee-pcb-layout/references/stubs.md#从配对切片估计模式转换) 可将配对切片转换为 S4P，用 ngspice 和混合模工具复算 SCD21，并检查各频点的[连续长度区间峰值](ee-pcb-layout/references/stubs.md#检查长度区间内部峰值)。可按[连续频带检查](ee-pcb-layout/references/stubs.md#检查频点之间的峰值)自适应细分频率，报告峰值上下界。

[四层板示例](ee-pcb-layout/references/guide.md#核对换层回流过孔) 在 KiCad DRC 通过后仍有一个换层点超出项目设定的 1.5 mm 搜索半径。工具逐孔报告距离、层跨度和孔环与两侧地铜的重叠面积，可选读入 DRC 报告排除孤岛。

## 定位跨缝走线

[参考铜覆盖检查](ee-pcb-layout/references/guide.md#检查参考铜覆盖) 按 KiCad 已保存的填充区域投影走线。示例板经 KiCad 原生重铺和 DRC 后，仍能检出 DP 中间 2 mm 的参考铜缺口。红色段缺少覆盖，紫色虚线沿地铜绕行 8 mm，比缺口弦长多出 6 mm。虚线仅表示几何路径。

![地铜缺口与两条走线](ee-pcb-layout/assets/split-detour.svg)

## 比较接收机灵敏度

[单音镜像抑制](ee-rf/references/iq-balance.md) 从非整周期记录中同时估计直流偏置和 I/Q 失配。示例的 Q 路增益高 4%，相位偏差 2°，镜像抑制约 31.62 dB。[固定校正矩阵复测](ee-rf/references/iq-balance.md#用独立记录验证固定校正矩阵) 在另一段负频偏单音上比较校正前后的镜像抑制。[多频点验证](ee-rf/references/iq-balance.md#用同一校正矩阵检查多个频偏) 进一步检查同一组系数在正负频偏下的裕量与缺测点，并可生成[单音复测清单](ee-sim-verify/references/project.md#导出-iq-单音复测清单)。

![固定 I/Q 校正前后的镜像幅度比与缺测点](ee-rf/assets/iq-sweep.svg)

[I/Q 采样到发射频谱](ee-rf/references/spectrum.md#从-iq-电压得到双边功率谱) 接收电压 CSV 或 [SigMF 二进制录制](ee-rf/references/spectrum.md#读取-sigmf-二进制录制)，用周期 Hann 窗或矩形窗计算双边功率密度。项目工具可直接将结果传给信道积分，检查电压标定、频率方向和功率归一化。

[发射功率与占用带宽](ee-rf/references/spectrum.md) 从带频格边界的功率谱计算信道功率、上下邻道泄漏比和 OBW。2.4 GHz 合成示例的 99% OBW 约为 1.982 MHz，上邻道 ACLR 比目标少 5 dB。

[接收机噪声预算](ee-rf/references/receiver.md) 按通道响应积分求等效噪声带宽，比较不同器件顺序的级联噪声系数。示例中 LNA 前置改善了 1.85 dB 的热噪声受限灵敏度，[双音干扰示例](ee-rf/references/blockers.md) 复用相同链路，发现 LNA 前置时带内三阶互调裕量为 −18.58 dB。两种排列各有一项未达标，实际阻塞仍需测量。

[接收机前端联合筛选](ee-rf/references/frontend.md) 将灵敏度、互调和压缩要求用于同一器件组合。合成示例枚举 8 个方案，其中 3 个在标称和高温工况均达标。

## 检查射频放大器稳定性

[双端口稳定性示例](ee-rf/references/stability.md) 从 S2P 计算 K、|Δ| 和双向 μ，给出最差被动端接相位，并可[复核源和负载反射范围](ee-sim-verify/assets/bounded-stability.json)。合成示例的三个带内采样点均通过，100 MHz 的带外点未通过。用[补扫计划](ee-sim-verify/assets/stability-resweep.json) 检查频带边界和样点间隔。用[补扫清单](ee-sim-verify/references/project.md#导出放大器稳定性补扫清单) 导出待测频率，按[两台仪器各自的频率刻度](ee-sim-verify/references/project.md#两台仪器使用不同频率刻度) 分配补测任务，按每段点数、每批段数和每批总点数生成[分段扫频表](ee-sim-verify/references/project.md#把复测清单转换为分段扫频表)，再[核对回读频率并归并多轮补测](ee-sim-verify/references/project.md#核对分段扫频回读与漏点重测)。[逐频对比](ee-sim-verify/references/project.md#逐频对比放大器稳定性) 可定位失败点迁移与漏测。见[两端失配范围图](ee-rf/assets/stability.svg)。

[实际端接下的换能功率增益](ee-rf/references/transducer.md) 联合源和负载的 S1P 与器件的 S2P 计算负载功率。2.4 GHz 合成示例中，双端匹配增益 6.99 dB，接入指定源和天线后为 5.03 dB。

## 计算射频级联损耗

[差分对偏斜诊断](ee-sim-verify/references/skew.md) 将共模转换分解为幅度和相位两项，按相对相位误差计算偏斜裕量。合成通道中正腿快 24 ps，虚拟补齐后最差 SCD21 从 −10.00 dB 降到 −26.02 dB。报告保留原始超限。[外部 S4P 对照](ee-sim-verify/references/skew.md#对照外部四端口文件) 可逐频点核对差模传输、模式转换和两端反射的复数误差。

[示波器串扰时序](ee-rf/references/xtscope.md) 从两端同步采集的 CSV 计算传播延时，逐边沿检查预算，并按采集相位与四端口预测对照。

[动态串扰](ee-rf/references/xtiming.md) 在两线同时翻转时扫描相对相位，估算接收端过阈时刻的提前和推迟，保留多次过阈与漏边沿的工况。

[时域串扰](ee-rf/references/edge.md) 用四端口 S 参数和四个并联 RC 端接生成周期波形，给出接收端正负峰、采样电压和越限时长。按[接收器噪声裕量](ee-rf/references/receiver_margin.md) 对照 ngspice 瞬态仿真，检查采样窗口、探头电容和带宽对结果的影响。

[双向串扰分析](ee-rf/references/coupling.md) 支持四端口 Touchstone 与频变限值。合成样例的 NEXT 峰值在 3.25 GHz，最差裕量却在 3 GHz。可用偶模、奇模参数生成 S4P，并用 ngspice 复算。

[多端口无源性检查](ee-rf/references/passivity.md) 给出最坏相干激励的端口幅相。复算 scikit-rf 公开阶梯微带线数据时，发现 4 个逐端口检查遗漏的轻微超限点。

[双端口群时延](ee-rf/references/group_delay.md) 从 S21 或 S12 的相位估计时延，在指定通带分别检查时延上下限与峰峰值，计入扫频步进、低幅度频点和相位误差。示例演示为什么测得 4 ns 波动仍无法确认满足 5 ns 上限，以及怎样通过加密扫频找回被混叠掩盖的 100 ns 延迟。可用[群时延项目计划](ee-sim-verify/assets/delay-project.json)生成含复测区间和最差窗口的验收表，也可[串联级联或去嵌结果](ee-sim-verify/assets/network-delay.json)。

[馈线与滤波器示例](ee-rf/references/cascade.md) 读取多个双端口 Touchstone 文件，保留接口反射的相位。合成样例中逐段相加得到 4.44 dB，级联后在 2.45 GHz 达到 5.42 dB，超过示例 5 dB 预算。可导出组合网络继续分析。

[匹配裕量与测量误差](ee-rf/references/match_bounds.md) 将馈点复反射误差范围与元件公差组合起来，区分确定超限和仍需复测的方案。

[匹配网络损耗与公差](ee-rf/references/match_loss.md) 对比反射、器件耗散与负载功率。示例的最差输入回损达到 16.99 dB，但负载最低只收到入射功率的 88.81%。

[单端口校准](ee-rf/references/osl.md) 利用非理想标准件估算方向性、源匹配与反射跟踪误差，独立验证后导出校准 S1P。可按开路电容、短路电感和偏移线参数[生成标准件](ee-rf/references/osl.md#按参数生成标准件)。[重复接插分析](ee-rf/references/osl.md#重复接插验证件) 区分固定偏差和各次连接的离散程度，列出最差频点与两份原始记录。

[天线馈点去嵌](ee-rf/references/feed.md) 从测量 S1P 移除馈线 S2P，计算复反射误差传播，并能导出 S1P 供匹配工具使用。示例的最差回波损耗从仪器端 11.13 dB 降至馈点 5.77 dB。

[夹具去嵌入示例](ee-rf/references/deembed.md) 支持单侧夹具、双侧夹具和 2xThru 参考线。教程附公开 VNA 扫频数据的复现步骤，分别检查夹具拆分偏差、器件回代残差和测量误差放大倍数。

## 用 TDR 定位阻抗变化

[从 VNA 反射数据到时域阻抗](ee-rf/references/tdr.md) 支持 Touchstone、[直流反射系数范围与阻抗包络](ee-rf/references/tdr.md#缺少直流点时检查验收结论是否稳定)、时间窗和[分段传播距离估算](ee-rf/references/tdr.md#分段估算反射位置)。[双向去嵌示例](ee-sim-verify/assets/tdr-fixture.json)复核去掉单侧夹具后两端的反射位置。下图为合成阶梯线，绿色带是示例 50 Ω ±5 Ω 容差，连续超限区间约为 88–183 mm。教程另有公开实测数据的复跑步骤。

![阶梯线时域反射与超限区间](ee-rf/assets/step.svg)

## 运行 openEMS 电磁仿真

[三维残桩对照](ee-pcb-layout/references/stubs.md#用三维场求解检查理想公式) 在屏蔽条带中心加入 1.4 mm 圆柱，细网格求得 21.75 GHz，低于理想开路支节的 26.77 GHz。工具同时复算无残桩直通、网格加密和缩短圆柱三种对照，支持双向激励导出 [S2P 样例](ee-pcb-layout/assets/stub-fine.s2p)，可直接用于[射频级联](ee-pcb-layout/references/stubs.md#双向激励与射频工具联用)。

[自由空间条带偶极子教程](ee-rf/references/fdtd.md) 演示从三维网格、集总端口到复数 Touchstone 文件和单频远场方向图的流程。需要 openEMS 与 Octave 接口。默认 make test 检查后处理，GitHub Actions 另设 openems 任务在 Debian 容器中实际求解两种网格，并用 scikit-rf 回读结果。

```sh
python3 ee-rf/scripts/dipole.py dipole.s1p --length-mm 60 --cell-mm 3 --far-hz 2.2e9
python3 ee-rf/scripts/pattern.py dipole.csv
uv run ee-sim-verify/scripts/check.py rf dipole.s1p --complex-trace
```

## 一次运行项目验证

[背钻与四端口回读计划](ee-sim-verify/assets/backdrill-project.json) 一次运行同板切片核对、连续频带求峰及 S4P 回读。见[复跑命令与证据说明](ee-sim-verify/references/project.md#从背钻切片复跑四端口回读)。

使用 [验证计划](ee-sim-verify/references/project.md) 统一执行多项工具，输出 Markdown 汇总表和 JSON 计算记录。路径基于计划文件所在目录解析。使用 [input_from](ee-sim-verify/references/project.md#在一次运行中传递测量数据) 直接连接噪声源辨识与扼流圈仿真，或用插损模型生成输入阻抗交互检查所需的数据。射频示例指定 RF-16 一项即可依次完成 RF-17 单端口校准、RF-15 馈线去嵌和 RF-16 匹配分析。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/project.json --out reports/board --jobs 4 --progress
# 仅复跑馈线匹配与共模扼流圈检查，自动补齐上游
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/project.json --only RF-16 --only EMI-07 --out reports/selected
```

[采集板示例](ee-sim-verify/assets/project.json) 预期 18 项满足、74 项超限、1 项未评级，因此退出码为 1。打开 reports/board.md 查看摘要，reports/board.json 查看完整数据。报告仅包含合成数据和模型结果。

[扫频覆盖示例](ee-sim-verify/references/project.md#检查扫频覆盖) 展示了相同频段、点数和最大间隔如何漏掉 100 MHz 陷波。可用 sweep 指定必测点，查看各级插值位置和复测区间。用 [retest.py 生成复测清单](ee-sim-verify/references/project.md#从报告生成复测清单)，可为两版的各级输入分别补齐直接采样点。

## 对比两版验证结果

[复跑 A/B 示例](ee-sim-verify/references/project.md#对比两版报告) 可以看到两版各有一项超限。新版解决了 SDA 上升慢的问题，却新增了 SCL 高电平过短的问题，还缺少电源阶跃复测。用以下命令比较已有 JSON，查看 reports/change.md 中的裕量变化和缺项。

```sh
python3 ee-sim-verify/scripts/compare.py reports/a.json reports/b.json --out reports/change
```

## 比较直流输入热插拔瞬态

[多轨供电时序](ee-power-emi/references/sequence.md) 从示波器 CSV 检查上电和掉电间隔，考虑电压误差、通道偏斜与阈值反穿。[复位释放示例](ee-power-emi/assets/reset-release.json)检查欠压或过压后的共同稳定时间。[快速重启示例](ee-power-emi/assets/restart.json)检查多轨是否同时充分放电。[使能前反弹示例](ee-power-emi/assets/restart-enable.json)只计入紧邻 EN 的连续低电压时间。[双阈值示例](ee-power-emi/assets/transitions.json)检查上升和下降时间。[爬升示例](ee-power-emi/assets/ramp.json)演示如何发现阈值到达前的累计回落。[轨间压差示例](ee-power-emi/assets/sequence-tracking.json)还检查采样点之间的变化，并用 ngspice 双路 RC 波形复核。

[12 V 线束接入示例](ee-power-emi/references/hotplug.md) 用 ngspice 核对阻尼支路的代价。输入过压峰值从 20.72 V 降到 13.39 V，正向浪涌从 23.08 A 升到 28.53 A，阻尼电阻单次吸收约 2.90 mJ。[多工况阻尼选型](ee-power-emi/references/hotplug.md#让同一组阻尼元件覆盖多种线束) 展示标称通过的三组元件为何都在短线束下超限。用[电源 CSV 回放](ee-power-emi/references/hotplug.md#用实测电源波形替换线性斜坡)比较线性和分段上升时的浪涌。[短时跌落示例](ee-power-emi/references/hotplug.md#检查输入跌落与回灌) 同时检查板端负压和反向电流。

## 对照 PDN 阻抗和负载脉冲

[错峰加载与卸载](ee-power-emi/references/burst.md) 扫描多路脉冲的相对启动时刻，比较指定抖动范围内的最小裕量。示例中同时加载时 ADC 跌落 9.31 mV，晚 200 ns 加载时跌落 11.70 mV。

[多负载转移阻抗](ee-power-emi/references/transfer.md) 用 RLC 网络或完整多端口 Touchstone 计算本地供电与回流间的电压扰动。共用电源示例中，ADC 在指定相位下峰值为 7.21 mV，独立相位上界为 11.23 mV。

[VNA 并联直通测量](ee-power-emi/references/shunt.md) 从双端口 S2P 提取毫欧级复阻抗，对照去耦模型。合成示例多出 25 pH 共用引线后，50 MHz 阻抗从 48.61 mΩ 升至 56.46 mΩ。报告区分明确超限和需要复测的频点。

[去耦电容组合筛选](ee-power-emi/references/decap.md) 从偏压曲线、安装电感、成本与数量约束比较 65 种装配。示例中再加一颗 100 nF 电容后，26.51 MHz 的反谐振峰超过 50 mΩ。可导出等效支路，接入阻抗和瞬态复算。

[用同一份支路表跑两项检查](ee-power-emi/references/pulse.md)。假设偏压降容后阻抗峰约为 0.799 Ω，超过 0.5 Ω 目标。对示例 0.1 A 单脉冲，ngspice 得到约 9.75 mV 的跌落。项目报告保留两项独立结论。可导出网表、电流和电压 CSV，与台架波形对照。

## 分析仪器导出的数据

- [多路 SAR 切换](ee-analog-precision/references/mux.md) 对比交替采样、丢首样和延长采集窗的误差与有效采样率，定位启动后中间轮次超限，估算预热时间并用 ngspice 复核。
- [光电二极管跨阻放大器](ee-analog-precision/references/tia.md) 按偏置配对结电容、并联电阻和暗电流，扫描反馈寄生，按相位裕量、峰值、带宽和输出噪声选反馈电容。[短光脉冲示例](ee-analog-precision/assets/tia-pulse.json) 另检查采样与恢复窗口内的振铃峰值，[周期脉冲示例](ee-analog-precision/assets/tia-periodic.json) 比较首拍和稳态，[启动检查](ee-analog-precision/assets/tia-startup.json) 定位中间拍超限。
- [跟随器双反馈](ee-analog-precision/references/dual_feedback.md) 通过低频远端取样校正隔离电阻上的压降，逐项检查多次交越、负载过冲和慢恢复。
- [运放容性负载与隔离电阻](ee-analog-precision/references/isolation.md) 对比反馈取样点、相位裕量、输出与负载过冲、建立时间及压降。示例的 33 Ω 通过 1 nF 测试，在 470 pF 下过冲超限。
- [示波器时钟边沿分析](ee-analog-precision/references/edges.md) 从电压波形或时间戳提取频偏、TIE、周期误差和相邻周期差。125 MHz 示例中，去掉频偏后 TIE 从 21.72 降至 1.44 ps RMS。
- [ADC 采样时钟预算](ee-analog-precision/references/jitter.md) 积分单边带相噪，反算时钟源允许抖动，独立报告离散调相边带。示例中 180 MHz 输入折叠到 55 MHz，75 dB 目标留给时钟源约 52 fs。
- [ADC 电源纹波与调制边带](ee-analog-precision/references/psrr.md) 支持读入多负载电源报告，合并同频混叠项。示例中两条约 20 µV 的谱线在采样后同相叠加，超过 30 µV 预算。
- [宽带噪声折叠](ee-analog-precision/references/aliasing.md) 从驱动级模型或单边噪声密度 CSV 计算采样后的带内噪声，分开报告原始通带与各镜像的贡献。
- [PWM 电流采样窗口](ee-analog-precision/references/pwm_sense.md) 从同步波形求各脉冲共同满足误差带和采集时间的触发刻度，保留再次越界造成的分离窗口。用 pwm_validate.py 锁定推荐刻度，在独立波形中定位余量最小的脉冲。
- [PWM 分档采样表](ee-analog-precision/references/pwm_sense.md#按指令脉宽分档) 按本周期生效的指令选取触发刻度，逐档报告已测试的脉宽与最差余量。用 pwm_trigger.py 检查双向跨档时触发是否跟上指令。
- [同步触发与模拟采集窗口](ee-analog-precision/references/pwm_sense.md#用同步触发标记复核实际采集窗口) 从同步波形识别漏触发、重复触发及采集越界，逐次计算时间余量。
- [双向电流检测误差](ee-analog-precision/references/current_sense.md) 比较分流器阻值和 Kelvin 取样，检查冷热工况、共模和输出摆幅，用 ngspice 复核自热。
- [运放噪声预算](ee-analog-precision/references/noise.md) 按频率积分电阻热噪声和运放电压、电流噪声，用 ngspice 复核白噪声。示例比较两种源阻抗对应的 ADC 输入 RMS 码数。
- [ADC 双向阶梯扫描](ee-analog-precision/references/histogram.md#双向阶梯扫描) 从重复读数估计上扫和下扫转换区间，按输入误差界限区分超限和待复测，可用整轮置信度检查重复样本是否充分，并按[目标检出率](ee-analog-precision/references/histogram.md#采集前按检出率规划重复次数)生成台架采集清单，再按原计划核对读数及[采样时序](ee-analog-precision/references/histogram.md#核对阶梯切换和实际采样时序)。[ngspice 引脚建立算例](ee-analog-precision/references/histogram.md#复核采样前的引脚电压)逐窗比较波形与误差带。
- [ADC 码密度](ee-analog-precision/references/histogram.md) 从斜坡或正弦采样估算 DNL、端点 INL 与缺码候选，支持原始码流和汇总计数。
- [ADC 单音 FFT](ee-analog-precision/references/fft.md) 规划相干采样频率，从码流计算 SNR、SINAD、THD、SFDR 和 ENOB，并列出折叠后的谐波位置。
- [从示波器 CSV 反推回路参数](ee-power-emi/references/ringing.md) 同时提取振铃频率和衰减率，检查多组波形是否支持同一组 RLC 参数，直接给出 RC 候选。
- [开关节点 RC 吸收](ee-power-emi/references/snubber.md) 从加电容前后的振铃频率反推寄生参数，用 ngspice 对照上升沿过冲、下降沿负峰和电阻平均功耗。示例 12 组候选中有 2 组满足两项预算。
- [RC 工况与公差扫描](ee-power-emi/references/snubber-corners.md) 比较两个驱动工况下的 108 个样点，定位最小电压裕量、最小功耗裕量和电阻脉冲负荷。
- [并联电容分流](ee-power-emi/references/cap_share.md) 对照不同回流电感下的单颗电流与损耗。示例中 3 MHz 两路电流接近反相，幅值分别达到端口电流的 5.70 和 5.72 倍。
- [输入电容纹波与损耗](ee-power-emi/references/cap_current.md) 按支路电流频谱和 ESR 曲线计算发热。双频示例的有效值在预算内，纹波损耗超出 11.25 mW。
- [示波器电感偏流测量](ee-power-emi/references/flux.md) 从绕组端电压和电流 CSV 分段积分，校正通道时差、零点和热态压降，对照增量电感曲线。
- [Buck 电感偏流与温升](ee-power-emi/references/inductor.md) 在相同标称电感量下比较偏流曲线、峰值、纹波和热态铜损。示例中有效电流低于额定值，器件温度仍超出预算 5.3 °C。
- [开关能量与探头时延](ee-power-emi/references/switching.md) 从同步电压、电流计算两段窗口的净能量，示例中 4 ns 边沿在中心校正时为 32 mW，残余时延扫描中最高为 33.44 mW。
- [探头时延校准](ee-power-emi/references/switching.md#从独立夹具估计探头时延) 从电阻夹具的上升沿与下降沿估算通道延迟，将交点残差代入开关能量积分。可叠加[测量前后零点偏移](ee-power-emi/references/switching.md#叠加电压和电流零点偏移)，检查功率预算是否仍满足。
- [RC 阻尼选型](ee-power-emi/references/damping.md) 交叉检查有效容值、阻抗间隔、支路纹波和电阻功耗。16 个合成组合中有 3 个在两个工况下都满足示例预算。
- [多端接噪声源辨识](ee-power-emi/references/norton.md) 用不同端接的同步相量拟合共模和差模源阻抗，再用独立负载复核，导出扼流圈仿真输入。
- [源内部的模式转换](ee-power-emi/references/norton.md#辨识源内部的模式转换) 比较独立模态和完整导纳矩阵的预测误差，检查端接变化是否足以区分两个耦合方向。
- [共模扼流圈四端口分析](ee-power-emi/references/choke.md) 用同步直通相量与单端 S4P 预测每线读数，固定噪声源扫描不同端接，区分插入损耗和换负载引起的变化。
- [差模插入损耗](ee-power-emi/references/insertion.md) 对照 50 Ω 夹具和变换器、LISN 复阻抗。在示例的 513 kHz 附近，同一滤波器从衰减 24.23 dB 变为放大 3.92 dB。
- [输入滤波器阻抗交互](ee-power-emi/references/interaction.md) 比较源侧与变换器的复阻抗，定位最小间隔和最大端口扰动增益。示例 RC 阻尼将峰值增益从 14.67 dB 降至 0.75 dB。
- [环路扫频与 ngspice 网表](ee-power-emi/references/loop.md) 提取所有增益与相位交越，区分多次交越、扫频不足和已观察到的裕量不足。
- [示波器 CSV](ee-power-emi/references/rail.md) 分开报告瞬态跌落、过冲、最后一次入带后的保持时长和稳态纹波。[越界事件示例](ee-sim-verify/assets/rail-events.json) 分别核对每次欠压和过压持续时间。[监控迟滞示例](ee-sim-verify/assets/rail-hysteresis.json) 对照电压越界与监控状态持续时间。[复位定时示例](ee-sim-verify/assets/rail-reset.json) 检查短故障过滤与连续复位时长。[双通道 RESET 示例](ee-sim-verify/assets/rail-pin.json) 核对引脚脉冲数量与边沿偏差。[引脚脉宽示例](ee-sim-verify/assets/rail-width.json) 逐个检查有效脉宽上下限。[非均匀采样示例](ee-sim-verify/assets/rail-ripple.json) 并列样点等权与时间积分交流 RMS，检查采样断档。
- [传导干扰分离](ee-power-emi/references/modes.md) 用两路同步 LISN 波形区分共模和差模，支持逐频点增益与相位校正。
- [EMI 改板前后对比](ee-power-emi/references/prescan.md#改板前后的逐点改善量) 按同频点计算降幅及其不确定度，可[分别校准前后读数](ee-power-emi/references/prescan.md#改板后重新校准)，支持共用、独立与[跨采集部分相关误差](ee-power-emi/references/prescan.md#两次采集之间部分相关)和[分频率校准](ee-power-emi/references/prescan.md#跨采集相关系数随频率变化)，导出[降幅区间图](ee-power-emi/assets/emi-change.svg)和全频点 CSV。可[检查频段峰值迁移](ee-power-emi/references/prescan.md#检查频段峰值迁移)并[比较频段最差裕量](ee-power-emi/references/prescan.md#比较频段最差裕量)，区分最高电平与最接近超限的频点。支持[同时要求降幅和绝对预留](ee-power-emi/references/prescan.md#同时要求降幅和绝对裕量)，可[分别复核两次关机背景](ee-power-emi/references/prescan.md#改板前后分别核对关机背景)并[检查环境漂移](ee-power-emi/references/prescan.md#检查关机背景漂移)，可分别指定[开关机电平差预算](ee-power-emi/references/prescan.md#按区间检查开关机电平差)和[背景不确定度预算](ee-power-emi/references/prescan.md#关机背景漂移不确定度)。[项目示例](ee-sim-verify/assets/emi-change-project.json) 分开报告局部恶化与改板后的绝对裕量。
- [跨工况追踪 EMI 峰](ee-power-emi/references/harmonics.md) 可比较 Buck、数字时钟的整数谐波、双频互调和固定频率解释，标出未分辨的峰，并为缺测工况生成[复扫区间](ee-power-emi/references/harmonics.md#为缺测轨迹安排复扫)，支持[回读频谱并生成草稿](ee-power-emi/references/harmonics.md#从复扫频谱回填候选峰)。

- [EMI 预扫不确定度](ee-power-emi/references/prescan.md#按频率合成预扫不确定度) 支持逐频点标准不确定度和[固定相关矩阵](ee-power-emi/assets/prescan-correlated.json)或[随频率变化的相关矩阵](ee-power-emi/references/prescan.md#按频率插值相关矩阵)，区分名义超限、区间跨界与预算缺失，支持[裕量区间图](ee-power-emi/assets/prescan-budget.svg)和[逐点复核表](ee-power-emi/references/prescan.md#查看裕量区间与导出复核表)。
- [EMI 接收机 CSV](ee-power-emi/references/prescan.md) 可核对[接收机过载状态](ee-sim-verify/assets/receiver-status.json)、检波器、RBW、驻留时间、开关机背景和[内部衰减复扫](ee-sim-verify/assets/attenuation-project.json)，可导出[双扫差值图](ee-power-emi/assets/attenuation.svg)，按校准表和分段限值计算逐点裕量，生成[开关机对照图](ee-power-emi/assets/ambient.svg)和复测清单，可导出给 ee-sim-verify 复核。

在仓库根目录运行以下合成示例。第一条命令测得 3 µs 建立时间。第二条在 60 MHz 处超出示例限值 3 dB，预期退出码为 1。

```sh
python3 ee-power-emi/scripts/rail.py ee-power-emi/assets/rail.csv --target-v 3.3 --start-s 0 --band-mv 20 --hold-s 2e-6 --max-settle-s 4e-6
python3 ee-power-emi/scripts/prescan.py ee-power-emi/assets/prescan.csv ee-power-emi/assets/prescan.json --reserve-db 3
```

## 快速检查设计裕量

以下四个例子分别检查端到端偏差、ADC 建立预算、PDN 降容和正向传输。均从仓库根目录运行，输出 JSON。示例特意保留负裕量，退出码为 1。逐条执行即可看到具体原因。

```sh
python3 ee-pcb-layout/scripts/delay.py ee-pcb-layout/assets/delay.csv --limit-ps 10 --reserve-ps 4
python3 ee-analog-precision/scripts/adc.py --bits 12 --span-v 1 --r-ohm 1000 --c-pf 100 --acq-ns 1000 --bound-uv 80
python3 ee-power-emi/scripts/pdn.py ee-power-emi/assets/pdn.csv --droop-mv 50 --step-a 0.1
uv run ee-sim-verify/scripts/check.py rf ee-sim-verify/assets/forward.s2p --parameter S21 --lower -3
```

| 示例 | 最差结果 | 进一步验证 |
| --- | --- | --- |
| 跨层布线 | 封装与板级合计偏差 7 ps，剩余 −1 ps | 对照 PCB 单独约束，确认封装是否已计入 |
| SAR ADC | 确定性误差约 125.4 µV，剩余 −3.33 µV | 复核实际采集窗和开关电容模型 |
| PDN 降容 | 标称 0.487 Ω，假设偏压下 0.799 Ω，超过 0.5 Ω | 对照器件曲线并加密扫频 |
| 双端口 | 200 MHz 时 S21 约 −6.02 dB，剩余 −3.02 dB | 核对校准平面和端口方向，在低谷附近加密扫频 |

## 许可

[MIT](LICENSE) 适用于本仓库原创内容。外链厂商文档、软件和模型各自遵循原许可。
