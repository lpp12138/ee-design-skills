# 项目验证计划

把设计阶段、实测和验收依据分开记录。先按产品要求确定判据，再运行计划。保留完整仓库，跨技能脚本按仓库相对位置查找。命令从仓库根目录执行，示例中的超限为预期行为。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/project.json --out reports/board
```

[示例计划](../assets/project.json) 覆盖电源环路、PDN 扫频和负载脉冲、负载恢复、布线偏差、走线和铜面直流压降、I²C 上拉、边沿与时钟脉宽、模式转换、双端口级联、去嵌入、时域反射、SAR 误差、码密度线性度、单音频谱、传导干扰分离和辐射预扫。复制到项目目录后，把 args 里的数据路径改为相对计划所在目录或绝对路径。--out 相对运行命令的当前目录，生成同名前缀的 .md 和 .json。每个文件单独替换，重用前缀会替换旧报告。需要对比版次时使用不同前缀。

## 并行执行与进度

```sh
mkdir -p reports
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/project.json \
  --out reports/board --jobs 4 --progress 2> reports/progress.jsonl
```

默认串行。`-j N` 或 `--jobs N` 最多同时运行 N 项检查，N 为正整数。仿真器自身也可能使用多个线程，按可用内存和 CPU 调整并发数。共享来源只执行一次，依赖它的检查等待来源完成。用 `input_from` 显式声明依赖，执行器不会从文件名推断先后顺序。各检查的手动导出文件应使用不同路径。

`--progress` 将进度逐行写到标准错误。每条 JSON 包含检查 `id`、状态 `state`、已完成数 `completed` 和总数 `total`。启动时状态为 `started`，结束时为该项的判定，另附从调度到返回的实际秒数 `elapsed_s`，含启动和清理耗时。完成顺序可以变化，报告仍按计划顺序排列，标准输出保留最终计数。

在检查期间按 Ctrl-C 会停止调度并终止正在运行的检查，退出码为 130。此时保留原报告并清理临时目录。已经写出的自定义导出文件不会回滚。最终写报告时，Markdown 和 JSON 各自独立替换。

## 限制单项执行时间

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/project.json --out reports/bounded --jobs 4 --timeout 60 --progress
```

默认不限时。`--timeout 60` 给每项检查 60 秒，排队和等待上游不占用这段时间。可在某条检查的 `args` 同级写入 `"timeout_s": 180` 单独覆盖默认值。两个选项都以秒为单位，允许正小数。先查看进度日志中的耗时，再结合机器负载设置余量。首次运行 uv 时安装依赖也计入时限。

同一项中，KiCad 走线提取和延迟分析共享时限。工具启动后达到时限会终止进程。在 macOS 和 Linux 上会终止同进程组内的仿真器，最多等待一秒后再强制结束仍占用输出管道的进程。启动、清理和报告写入可能使总耗时超过设定值。

超时是执行异常，整次运行返回 2。JSON 结果和结束事件会记录 `timed_out: true` 和 `timeout_s`。依赖该输出的项目报告来源异常，独立项目继续。修正输入或调整时限后，用 `--rerun-from reports/bounded.json` 复跑。若计划里单独写了 `timeout_s`，调整这项时请修改计划。

## 只复跑需要的检查

调整馈线或共模扼流圈后，可以从当前计划里点选检查。下面第一条命令同时复跑 RF-16 和 EMI-07，自动加入 RF-17 的单端口校准、RF-15 的负载还原与 EMI-06 的噪声源提取。第二条命令复跑上次局部报告中仍有问题的检查。示例含超限数据，命令可返回 1。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/project.json --only RF-16 --only EMI-07 -j 2 --out reports/selected
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/project.json --rerun-from reports/selected.json --out reports/recheck
```

- `--only` 可重复。与 `--rerun-from` 合用时取并集，按计划顺序出报告。每项只跑一次。
- 旧报告只提供编号和判定。超限、证据不足、未评级、执行异常的项目会使用当前计划里的数据路径、模型和判据重新计算。上游按当前 `input_from` 重新运行。旧报告未覆盖的项目不会自动加入。
- 编号已移除时会列出无法匹配的编号。没有待复跑项且没点选其他检查时停止，返回 2，不写空报告。需要整板结论时去掉两个筛选参数。输出前缀与旧报告分开。
- JSON 的 `scope` 列出计划总数 `total`、选中的 `requested`、自动补齐的 `dependencies` 和未运行的 `omitted`。退出码和统计仅针对执行的项目，包含自动补齐项。未筛选的报告沿用原格式。
- `compare.py` 会把任一侧明确跳过的编号列为“本次未对比”。两边都只跑同一子集时仍提示复核，若无执行异常或超限则返回 3。完整报告间的真实增删仍会单独标记。

## 写一条检查

每条检查用唯一字符串 id。name 为报告标题，evidence 写数据来源、板版次、测量面、工况和仪器或模型版本，source 写规格编号、版本、条款和判据。args 是命令行参数的字符串数组。不要把管道、重定向或程序名写进 args。工具和对应脚本同名。

| tool | 输入与用途 |
| --- | --- |
| sequence | [多轨上电和掉电时序](../../ee-power-emi/references/sequence.md)，按事件阈值、保持窗口和延迟上下界检查同步波形 |
| skew | [差分对偏斜](skew.md)，S4P、极性、偏斜先验与 SCD21 上限，按原始测量判定并对比虚拟补偿 |
| crystal | [晶振负载与起振](../../ee-pcb-layout/references/crystal.md)，按已装电容判定，保留候选电容及角点 |
| strobe | [源同步接收时序](../../ee-pcb-layout/references/strobe.md)，根据同步采集的时钟与多条数据线检查建立保持和共用延迟 |
| weave_fit | [玻纤试片校准](../../ee-pcb-layout/references/weave.md#用独立试片验证时延变化幅度)，校准通过后单独检查已装偏斜裕量。见 PCB-10 和 [PCB-15 指定铜层校准](../../ee-pcb-layout/references/weave.md#让校准参数进入指定线对或铜层) |
| kicad_weave | [KiCad 中心线偏斜](../../ee-pcb-layout/references/weave.md#从-kicad-读取实际中心线)，按网络与端点读取走线，计入圆弧积分误差。PCB-11 检查同层，PCB-12 复核[跨层与过孔](../../ee-pcb-layout/references/weave.md#跨层与过孔时延差)，PCB-13 检查[拼板角度公差](../../ee-pcb-layout/references/weave.md#拼板角度公差与区间内峰值)，PCB-14 比较[多对联合选角](../../ee-pcb-layout/references/weave.md#为多组差分对选择同一拼板角度) |
| weave | [玻纤编织与偏斜](../../ee-pcb-layout/references/weave.md)，按两腿中心线与布纹工况核对现有拼板角，比较候选方向。见 PCB-09 |
| deskew | [差分对延迟选档](../../ee-pcb-layout/references/deskew.md)，按固定接收时钟与各工况实际延迟评估同一个发送档位 |
| channel | [S2P 通道眼图](../../ee-pcb-layout/references/channel.md) 和 [S4P 差分接收](../../ee-pcb-layout/references/differential.md)，差分模式另查共模和可选单腿电压限值 |
| series_route | [KiCad 串联电阻走线](../../ee-pcb-layout/references/series-route.md)，由四个焊盘确定两条网络，用各层延时和过孔延时复算固定位置。见 TERM-03 |
| placement | [源端电阻位置](../../ee-pcb-layout/references/placement.md)，保持总飞行时间与采样时刻，扫描电阻前后的走线比例与阻值。见 TERM-02 |
| termination | [源端串联匹配](../../ee-pcb-layout/references/termination.md)，ngspice 传输线瞬态与固定参考眼图，按已装阻值和公差端点评级 |
| eye | [NRZ 眼图](../../ee-pcb-layout/references/eye.md)，已知码型与波形 CSV，缺失 UI 单列，按完整建立保持窗口判定 |
| pwm_aperture | [同步触发与模拟窗口](../../ee-analog-precision/references/pwm_sense.md#用同步触发标记复核实际采集窗口)，检查触发次数和采集越界。见 CSA-06 |
| pwm_trigger | [跨档触发日志](../../ee-analog-precision/references/pwm_sense.md#核对跨档触发日志)，检查连续周期的触发偏差与边界覆盖。见 CSA-05 |
| pwm_table | [分档触发刻度表](../../ee-analog-precision/references/pwm_sense.md#按指令脉宽分档)，检查每档的选窗和独立验证覆盖。见 CSA-04 |
| pwm_validate | [独立 PWM 波形验证](../../ee-analog-precision/references/pwm_sense.md)，锁定选窗刻度并检查最差时间余量。见 CSA-03 |
| pwm_sense | [PWM 电流采样窗口](../../ee-analog-precision/references/pwm_sense.md)，按完整采集时间和抖动求各脉冲的共同触发刻度。见 CSA-02 |
| current_sense | [双向电流检测](../../ee-analog-precision/references/current_sense.md)，比较分流器自热、额外取样铜阻、放大器与 ADC 的范围和静态误差。见 CSA-01 |
| tia | [光电跨阻放大器](../../ee-analog-precision/references/tia.md)，按已装反馈电容检查稳定性、带宽与积分噪声 |
| dual_feedback | [跟随器双反馈](../../ee-analog-precision/references/dual_feedback.md)，检查各交越及闭环极点，用 ngspice 扫描反馈电容、过冲与建立时间 |
| isolation | [跟随器隔离电阻](../../ee-analog-precision/references/isolation.md)，扫描多个负载点，需 ngspice，按已装阻值判定 |
| edges | [时钟边沿测量](../../ee-analog-precision/references/edges.md)，时间戳或电压波形 CSV、标称频率和时域限值 |
| jitter | [时钟相噪与抖动](../../ee-analog-precision/references/jitter.md)，单边带相噪 CSV、独立抖动与多输入频率 SNR 目标 |
| psrr | [ADC 供电杂散](../../ee-analog-precision/references/psrr.md)，纹波谱线、PSRR 或边带响应和可选的多负载 PDN 报告 |
| burst | [多负载瞬态](../../ee-power-emi/references/burst.md)，复用 RLC 网络，扫描脉冲时延与抖动窗口，对照 ngspice 直接仿真 |
| transfer | [多负载转移阻抗](../../ee-power-emi/references/transfer.md)，RLC 网络或多端口 Touchstone、负载相位与各端口预算 |
| shunt | [两端口并联直通法](../../ee-power-emi/references/shunt.md)，S2P、复数误差半径、拓扑残差限值与可选 PDN 支路表 |
| decap | [去耦组合](../../ee-power-emi/references/decap.md)，按偏压曲线、安装电感、装配数量和成本筛选满足全部工况的组合 |
| check | 首个参数为 spice、rf 或 emi，随后是网表、Touchstone 或已修正 CSV |
| crosstalk | KiCad 板文件、受扰网络、干扰网络、铜边净距筛选值和允许的连续并行长度，见 [串扰筛查](../../ee-pcb-layout/references/crosstalk.md) |
| stubs | KiCad 板文件和铜层深度 JSON，按两侧未用孔段估计首次陷波下界，见 [残桩示例](../../ee-pcb-layout/references/stubs.md) |
| delay、impedance、return_path、stitch | 分层路径 CSV、截面参数 JSON、KiCad 参考铜投影或换层回流过孔检查 |
| irdrop | KiCad 板文件、取电点、铜厚与恒流负载配置，计算各支路直流压降，可用 [热阻配置](../../ee-pcb-layout/references/thermal.md) 对比冷态与稳态 |
| thermal_fit | [稳态测量 CSV](../../ee-pcb-layout/references/thermal-fit.md)，用 max_error_c 检查留出工况的最大绝对温度误差 |
| sheet | KiCad 单层铺铜与接触框，复核压降与网格加密变化 |
| bridge | KiCad 多层铺铜、孔壁与接触区配置，求跨层压降和各孔电流 |
| i2c | 每线上拉参数 JSON，可附示波器 CSV 和实测供电 |
| cap_share | [并联电容分流](../../ee-power-emi/references/cap_share.md)，按测点选择是否计入供电支路，核对单颗纹波与发热。见 PWR-11 |
| cap_current | [输入电容纹波与损耗](../../ee-power-emi/references/cap_current.md)，从支路电流逐频核算 ESR 发热，单独检查直流偏移。见 PWR-10 |
| flux | [示波器电感测量](../../ee-power-emi/references/flux.md)，从端电压和支路电流复算各区间电感，对照偏流曲线。见 PWR-09 |
| inductor | [降压电感选型](../../ee-power-emi/references/inductor.md)，从增量电感曲线计算正电流 CCM 峰谷值、纹波和热态损耗。见 PWR-08 |
| probe_delay | [夹具校准](../../ee-power-emi/references/switching.md#从独立夹具估计探头时延)，核对上升和下降沿的时延残差。见 PWR-12 和 PWR-13 |
| switching | [开关能量与探头时延](../../ee-power-emi/references/switching.md)，同一时基的电压与电流 CSV，逐点比较开通、关断净能量及相应功率，可叠加校准时延和零偏范围。见 PWR-07、PWR-13、PWR-14 |
| ringing | [示波器 CSV](../../ee-power-emi/references/ringing.md)，拟合各组振铃、校正阻尼、推算回路损耗，继续筛选 RC。示例 PWR-05 使用此入口 |
| snubber | [开关节点振铃](../../ee-power-emi/references/snubber.md)，拟合回路 LC，用 ngspice 筛选双边超调和电阻功耗均满足的串联 RC。PWR-06 覆盖[工作点与公差](../../ee-power-emi/references/snubber-corners.md) |
| damping | 复阻抗扫频和阻尼候选表，检查不同工况的阻抗、纹波与热耗 |
| norton | [多端接噪声源辨识](../../ee-power-emi/references/norton.md)，检查独立端接的两线复电压预测误差及有效频点数。--coupled 同时给出最弱方向的电压离散度和独立模态模型的对照误差 |
| choke | [共模扼流圈](../../ee-power-emi/references/choke.md)，同步双通道复电压、四端口 S4P 和不对称端接下的逐线裕量。默认按原端接评级，若所有负载均需满足，则给 envelope_worst.margin_db 设置 min 为 0 |
| insertion | [差模插入损耗](../../ee-power-emi/references/insertion.md)，比较复阻抗和 50 Ω 端接，按已装方案计算传导噪声裕量 |
| interaction | 复阻抗 CSV 或 ngspice 网表，比较输入滤波方案的阻抗间隔及阻抗比到 −1 的距离 |
| loop、rail、pdn、pulse、prescan | 环路扫频、示波器波形、PDN 阻抗、负载脉冲或接收机扫频 |
| modes | 同步双通道 LISN 时域 CSV，分离每线共模与差模频谱 |
| mux | 各通道 RC、共用采样电容和扫描顺序，用 --startup-scans N 检查连续 N 轮和周期稳态建立误差，报告有效采样率。ADC-06 取前 8 轮 |
| aliasing | 驱动级 JSON 或单边噪声密度 CSV，比较不同采样率的带内总噪声和镜像贡献 |
| noise | 同相驱动级 JSON，检查不同源阻抗下的带内噪声与 RMS 码数 |
| adc、fft、histogram | SAR 参数、单音采样数据、斜坡或正弦码密度 |
| frontend | 多工况选型 JSON，统计同时满足灵敏度和双音要求的固定组合 |
| blockers | 双音配置和接收机链路，计算带内三阶互调、压缩余量和所需回退量 |
| receiver | 接收机链路 JSON，可附通道响应 CSV，比较不同级联顺序的噪声与灵敏度 |
| transducer | S2P 和可选的源、负载 S1P，核对换能功率增益和负载吸收功率 |
| edge | [四端口时域串扰](../../ee-rf/references/edge.md)，按周期梯形脉冲与并联 RC 端接计算受扰线峰值、静态电平裕量和越限时长 |
| xtscope | [示波器串扰时序](../../ee-rf/references/xtscope.md)，配对两端边沿，比较静止基线、逐次裕量及四端口模型误差 |
| xtiming | [动态串扰](../../ee-rf/references/xtiming.md)，扫描两线相位差，对比上升沿与下降沿的过阈偏移和时间预算 |
| coupling | [双向串扰](../../ee-rf/references/coupling.md)，S4P、频变限值 CSV、端口顺序和可选最大扫频间隔，汇总 NEXT/FEXT 裕量及超限频点 |
| passivity | [多端口 Touchstone](../../ee-rf/references/passivity.md)，检查相干最大功率比，可选互易和无损误差上限 |
| group_delay | [双端口群时延](../../ee-rf/references/group_delay.md)，用通带时延范围、峰峰值和相位误差判断，支持加密复测 |
| stability | 放大器 S2P，检查带内外无条件稳定判据、双向 μ 裕量和最差端接 |
| cascade | 按信号方向排列的多个 S2P，复核插损与两端回波损耗 |
| match_loss | [匹配网络耗散](../../ee-rf/references/match_loss.md)，检查标称值、公差组合和负载净吸收功率 |
| osl | [单端口校准](../../ee-rf/references/osl.md)，按独立验证件的复反射偏差、重复接插差异和待测件回损分别判定，支持参数化标准件，见 RF-17、RF-18、RF-19 |
| feed | [天线馈点去嵌](../../ee-rf/references/feed.md)，从 S1P 和馈线 S2P 还原馈点反射，按误差区间判断回损 |
| deembed | 组合 S2P 和左右夹具或 2xThru，提取器件 S 参数并回代 |
| tdr | 等间隔复数反射数据，计算时窗内的表观阻抗和连续超限区间 |
| match、pattern | 单端口复数数据和匹配候选，或完整球面方向性 CSV |

metrics 选择要展示的数字，path 用点分隔嵌套字段，例如 worst.hz。含点的层名用数组形式 ["layers","F.Cu","current","margin_ohm"]，列表索引从零开始。unit 仅标注单位，不换算。min 和 max 是可选的附加闭区间限值。某项原本没有限值时，可以这样对观测值评级。已有工具判据同时保留，不能用宽松的附加限值覆盖原始超限。展示值按七位有效数字格式化，判定使用原始精度。

以下是可单独保存的最小计划。把它放在板文件和 pair.json 旁，delay 将先提取 KiCad 走线，内部 CSV 只临时落盘，内容保存在结果 JSON 的 routes_csv。routes 中可额外给出 stack_report 指向 impedance.py 生成的 JSON。

```json
{
  "title": "路径预算",
  "checks": [{
    "id": "PCB-01",
    "name": "端到端偏差",
    "tool": "delay",
    "routes": {"board": "pair.kicad_pcb", "config": "pair.json"},
    "args": ["--limit-ps", "13"],
    "evidence": "示例几何，假设传播速度",
    "source": "演示限值 13 ps",
    "metrics": [{"path": "skew_ps", "label": "偏差", "unit": "ps"}]
  }]
}
```

### 从报告生成复测清单

运行上面的 A、B 两个方案后，直接用报告 JSON 生成 CSV。第一条只补 B 版计划的覆盖缺口。第二条为两版安排共同的直接采样频率。

```sh
python3 ee-sim-verify/scripts/retest.py reports/grid-b.json --out reports/retest-b.csv
python3 ee-sim-verify/scripts/retest.py reports/grid-a.json --align-with reports/grid-b.json --out reports/retest-both.csv
```

单独检查 B 只需补 100 MHz。对齐两版时，A 已经有 100 MHz 但缺 120 MHz，B 正好相反。复测清单会列出两条请求。

| check_id | report | stage | file | hz | reason | source_path |
|---|---|---|---|---:|---|---|
| RF-100 | reports/grid-b.json | input | sweep-b.s2p | 100000000 | align | sweep-b.s2p |
| RF-100 | reports/grid-a.json | input | sweep-a.s2p | 120000000 | align | sweep-a.s2p |

- required 表示补测计划规定的频点。容差范围重叠时，一个原始点只能用于一次匹配。例如要求 100、101、102 Hz，允许偏差 1 Hz，已有 101 和 102 Hz 时，会请求 100 Hz。
- gap 表示在已有直接采样点和待补必测点之间等分过宽的区段。例如 100、300 MHz 之间要求测 150 MHz，最大间隔为 75 MHz，工具会先加入 150 MHz 再补 225 MHz。
- 频率按报告数值的十进制表示比较。间隔和容差均包含端点。例如 2400000000.0 至 2400000000.3 Hz 之间要求最大间隔 0.1 Hz 时，补 2400000000.1 和 2400000000.2 Hz 即可。若浮点频率网格无法表示所需间距，unresolved 中会出现 frequency_resolution，返回 3。请核对采集仪器的实际频率分辨率，已被输入文件舍去的有效数字无法还原。
- align 表示在两份报告相同 ID、相同工具的检查中，补齐任一方已经使用的频点，包括插值位置。两版的最大间隔要求不同时采用较小值。仍须统一分析频段、测试条件和判据后再对比。
- 级联的 stage 是从 1 开始的级号，去嵌入和换能增益使用输入角色名。只有缺少直接数据的输入会收到请求。其他工具按整项列出 input。file 是数据来源提示，可能是配置文件或空值。多端接辨识要在目标频点重新取得各个拟合和验证端接的相量。
- source_path 保留输入来源路径。相对路径以原计划所在目录为基准，绝对路径保持不变。级联的 a/port.s2p 和 b/port.s2p 能据此区分。校准、馈线去嵌和匹配串联时沿用各原始输入的路径。旧报告或来源不明时该列可能为空或仅有文件名。
- 标准输出的 requests 按检查、报告和输入统计。返回 0 表示已生成计划，即使清单只有表头。若只有一个锚点且仅指定间隔，工具无法推断带边，在 unresolved 中记录 need_band_edges。对齐时缺少对应报告项、覆盖数据或工具不一致，记录 missing_or_incompatible_grid。这两种情况返回 3 并保留其他可执行请求。输入或输出错误返回 2。
- 单端口校准已采到但无法使用的频点会在 unresolved 中标为 invalid_calibration，返回 3。查看 calibration_issues 里的频率、原因和接插文件对。RF-18 的 2.45 GHz 应先复核接插，清单只对真正缺失的网格点提出补测请求。
- 工具只规划频率覆盖，不能恢复校准、操作仪器或确认产品达标。按仪器频率分辨率核对拟补频点，复测后将新的原始数据交给 project.py 重跑。若仪器更改点数后需要重新校准或全带重扫，应以完整新扫频替换旧数据。

## 在一次运行中传递测量数据

给接收方设置 input_from，值为同一计划中的来源检查 ID。脚本按依赖先运行来源检查，每个来源只计算一次，多个接收方可复用同一份数据。报告仍按计划顺序排列。支持以下组合。

| 来源 | 接收方 | 自动传递的数据 |
|---|---|---|
| cascade 或 deembed | group_delay 或 tdr | 级联或去嵌的 S2P，含插值频点标记。接收方省略第一个文件参数 |
| osl | feed | 校准面完整 S1P。接收方从馈线 S2P 参数开始填写，省略第一个 S1P 参数 |
| feed | match_loss | 馈点复反射及误差圆盘。接收方保留配置文件并省略 --load 和 --feed-report。源端无法恢复完整数据时不回退到示例负载。报告以 export_s1p 保存标称结果 |
| norton | choke | 参考端接的直通复电压、负载和逐频源阻抗或完整导纳矩阵 |
| modes | choke | 通道校准后的同步复电压，源阻抗和负载取自扼流圈配置 |
| pwm_table | pwm_trigger | 本次运行的分档结果 JSON，接收方只填事件 CSV 和容差 |
| insertion | interaction | 每个滤波方案的复输出阻抗及变换器输入阻抗 |

### 从双端口网络复核群时延

[示例计划](../assets/network-delay.json) 将两项群时延检查排在来源之前。运行器按依赖自动生成临时 S2P，JSON 的 export_s2p 保留文件内容。上游不要另填 --export。只复跑去嵌及其时延检查时可加 --only DUT-GD。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/network-delay.json --jobs 2 --out reports/network-delay
```

合成级联网络的最差插损约 5.42 dB，满足 6 dB 预算，时延峰峰值却约为 0.286 ns，超过 0.2 ns。另一组双夹具数据去嵌后滤波器的峰峰值接近零。完整计划预期三项满足、一项超限，退出码 1。样例的相位误差为假设值，实测时应包含夹具模型与去嵌引入的误差。

上游插损超限不会自动判定时延失败。上游证据不全会传给时延项，已经确认的超限仍会保留。已标记的插值点不计入直接采样覆盖，跨越该点的窗口也无法用于验收。详见[群时延的数据来源](../../ee-rf/references/group_delay.md#级联和去嵌数据的来源)。

同一 S2P 可以供群时延和双向 TDR 共用。参见[去嵌前后的参考面检查](../../ee-rf/references/tdr.md#去嵌前后从两端复核参考面)。TDR 的 sweep 只统计输入文件的频点，插值点或后补的直流点不能满足直接采样要求。

### 复跑校准、去嵌和匹配

从仓库根目录执行。示例的两项超限会使进程返回 1。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/project.json \
  --only RF-16 --jobs 4 --progress --out reports/antenna
```

| 执行顺序 | 输入与结果 | 判定依据 |
| --- | --- | --- |
| RF-17 单端口校准 | 三件标准、独立验证件和待测原始 S1P，校准面最差回损 11.13 dB | 验证件复反射绝对误差 ≤0.005，校准面回损 ≥10 dB |
| RF-15 馈线去嵌 | 本次校准 S1P 和馈线 S2P，馈点标称最差回损 5.77 dB | 单独假设校准面误差半径 0.01，馈点回损下界 5.46 dB |
| RF-16 匹配预算 | 馈点误差圆盘和元件公差，现装方案负载净吸收下界 88.24% | 匹配后回损 ≥15 dB，净吸收 ≥94% |

计划中的 input_from 分别填直接上游的 ID。即使检查倒序排列或多个检查共用同一来源，串行与并行都按依赖执行一次。任务进度按实际顺序输出，最终表格遵照计划顺序。JSON 中 RF-17 和 RF-15 的 export_s1p 分别保留两个参考面的标称数据。

独立验证失败或校准无法求解时，后两项标记为证据不足。若只是在校准面或馈点回损超限，仍可继续分析下一个参考面。已知超限与必测频点缺失可以同时出现，missing_coverage_from 会标明缺点的上游检查。retest.py 会列出需要补齐的标准定义、测量记录和馈线文件，标准定义应从校准件模型取得。compare.py 会沿整个依赖链核对配置、内联标准件模型、S1P 标准定义值、参考阻抗、校准门槛和覆盖条件，避免直接对比不同校准判据下的匹配裕量。

### 电源与干扰示例

下面是[整板示例](../assets/project.json)中 EMI-06 和 EMI-07 的精简写法，路径相对 ee-sim-verify/assets。norton 的 --export、modes 的 --csv、insertion 的 --impedance 和接收方输入由计划运行器填写。choke 保留配置文件参数，省略 --capture。interaction 只写选项，省略开头的阻抗文件名。

```json
{
  "checks": [
    {
      "id": "EMI-06",
      "tool": "norton",
      "args": ["../../ee-power-emi/assets/norton_mixed.csv", "--coupled",
               "--reference", "ref", "--min-spread-uv", "2", "--max-error-uv", "1"],
      "metrics": [{"path": "accepted", "min": 3}]
    },
    {
      "id": "EMI-07",
      "tool": "choke",
      "input_from": "EMI-06",
      "args": ["../../ee-power-emi/assets/choke.json"],
      "metrics": [{"path": "worst.margin_db", "unit": "dB", "min": 0}]
    }
  ]
}
```

源模型通过了三个频点的独立验证，装入扼流圈后仍在 0.8 MHz 正线超出目标约 7 dB。另一组 EMI-03 和 EMI-08 复用同一套模型，阻尼候选的差模噪声裕量为 +3.87 dB，但仍有 129 个频点不满足阻抗交互判据。两次检查分别评级，前一项超限不影响后一项使用有效数据。

- JSON 的来源检查记录保留 export_csv 或 export_s1p，可提取复算。临时文件在本轮结束时清理。若来源执行异常，接收方报告所引用的 ID 和错误，其他独立检查继续运行。
- 当源辨识验证失败或相量未校准时，choke 跳过对应行。Markdown 预览前四个跳过频点及原因，JSON 的 data.skipped 保留完整列表。若有效点仍有超限，报告同时标注覆盖不全。若没有可用点，报告证据不足。
- 计划中每条路径仍需一致的端口顺序、参考面和偏置条件。modes 的输入必须是未装扼流圈时的直通测量。已装器件的波形若再次作为输入，会重复计入滤波效果。

## 检查扫频覆盖

在同一条检查里增加 sweep，分别约束必须直接采样的频点和允许的最大频率间隔。下面的示例要求两端与 100 MHz 谐振点都有数据，相邻原始点间隔不超过 40 MHz。

```json
"sweep": {
  "required_hz": [60000000, 100000000, 160000000],
  "max_gap_hz": 40000000,
  "tolerance_hz": 0
}
```

- required_hz 和 max_gap_hz 可只用其一。最大间隔只检查相邻点，至少需要两个原始点。要保证两端覆盖，显式列出带边。tolerance_hz 为匹配必测点时允许的绝对频差，默认 0。每个原始点最多匹配一个不同的目标频率。
- JSON 的 coverage.hz 记录实际分析频率。级联、去嵌入和换能增益的 interpolated_hz 分别记录各级或各输入插值的频率。只要任一输入在该处做了插值，该点就不能满足直接采样要求，也不能用来缩短原始点间隔。direct_count 只反映提供给工具的数据，无法识别仪器内部处理或上游已完成的插值。
- missing_hz 列出未命中的目标，excess_gaps 列出过大的相邻间隔。已知超限保留，另注覆盖不全。仅有覆盖缺口时判定证据不足。报告对比会检查完整频率序列、插值位置与 sweep 条件，任何变化都会停止对该项计算改善量，即使两版极值相近。
- 支持 check 的 rf 和 emi 模式、skew、group_delay、tdr、edge、xtiming、match、match_loss、cascade、deembed、osl、feed、passivity、stability、transducer、coupling、prescan、modes、insertion、interaction、norton 和 choke。modes 和 prescan 使用可评估频点，norton 使用通过独立验证的点，choke 使用参与预测的点。通用 SPICE 结果的横轴可能是时间，不能直接套用此规则。

### 双端口群时延验收

在仓库根目录运行[双路径合成示例](../assets/delay-project.json)。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/delay-project.json --out reports/delay
```

- GD-01 的峰峰值估计为 4 ns，误差范围约 2.89–5.11 ns，跨过 5 ns 限值，证据不足。GD-02 使用加密复测，峰峰值满足 6 ns 上限，最差窗口时延约 112 ns，超过示例允许范围。整份计划预期退出 1。
- 在 args 中使用 --delay-range-ns 和 --max-ripple-ns，保留测量误差判定。metrics 中重复设置 min 或 max 会额外比较所选字段的数值。若没有工具限值或额外指标限值，完整测量按未评级处理。缺测、孔径不一致或误差跨限按证据不足处理。有效窗口已经明确超限时仍保留超限结论，并记录其余不确定性。
- sweep 检查分析带内实际输入的频点，窗口中心不能代替实测点。复测时 coverage.hz 使用加密后的频点，coverage.original_hz 保留窗口端点所在的原始网格。任一网格变化都会停止跨版改善量计算。频点覆盖与相位可用性分开检查，完整网格仍可能存在低幅度缺口。

### 复现一次漏测

[方案 A](../assets/sweep-a.json) 与[方案 B](../assets/sweep-b.json) 使用同一合成响应。50 Ω 直通线上并接一个串联 RLC 支路，R 为 2 Ω，L 为 1 µH，C 按 100 MHz 串联谐振取约 2.533 pF。支路阻抗为 Z 时，S21 = Z/(Z + 25 Ω)。两次都从 60 扫到 160 MHz，各取 5 点，最大相邻间隔都是 40 MHz。只有中间一点从 100 移到了 120 MHz。

![两套采样频率落在同一条响应曲线上，B 漏测了 100 MHz 陷波](../assets/sweep.svg)

从仓库根目录逐条运行，预期退出码依次为 1、3、3。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/sweep-a.json --out reports/grid-a
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/sweep-b.json --out reports/grid-b
python3 ee-sim-verify/scripts/compare.py reports/grid-a.json reports/grid-b.json --out reports/grid-diff
```

A 的最低 S21 为 −22.61 dB，低于 −3 dB 下限。B 的最低采样值约 −0.059 dB，但没有测到 100 MHz。报告会列出该缺口，并将两版标为频点变化。复测时应在陷波附近加密采样，再用一致频率重跑两版。[Keysight FieldFox 扫频说明](https://helpfiles.keysight.com/csg/A_Series_FieldFox_WebHelp/Chapter_5_NA_%28Network_Analyzer%29_Mode.htm)还提醒，更改点数可能触发校准插值，需记录实际校准状态。

## 判读与回归

每次执行计划中的所有检查。Markdown 汇总关键测量值，JSON 还含计划参数、各工具原始结果、退出码和异常信息。某条工具运行失败时继续其他检查。汇总退出码按下表从上到下取首个符合项。

| 退出码 | 解释 |
| --- | --- |
| 2 | 计划有误或至少一个检查未正常执行。计划本身无法读取时不生成新报告 |
| 1 | 至少一项超限。若校准表未覆盖其他频点，报告同时注明覆盖不全 |
| 3 | 未见已知超限，仍有未评级或证据不足的项目。检查判据是否齐全、扫频或保持时间是否足够 |
| 0 | 每项都满足已配置的判据 |

未评级包括仅记录基线的 FFT 和匹配候选。证据不足包括采集窗不足、需要的环路交越未出现、EMI 校准不完整，以及受限指标的值为 null。不存在的指标路径表示计划有误。项目报告不改变各工具的模型边界，也不自动证明未采样区间、硬件行为或合规性。

## 对比两版报告

先在相同条件下各跑一次验证，分别保存结果。compare.py 只读取已有报告，无需接入仪器或重跑仿真。下面的 [A 版](../assets/revision-a.json) 和 [B 版](../assets/revision-b.json) 使用合成数据。三条命令均有已知超限，预期各自返回 1。在启用自动遇错退出时，逐条运行并检查退出码。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/revision-a.json --out reports/a
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/revision-b.json --out reports/b
python3 ee-sim-verify/scripts/compare.py reports/a.json reports/b.json --out reports/change
```

两版都有一个超限项。打开 reports/change.md 才能看出变化方向。reports/change.json 保留两版检查定义、证据、状态和对应指标。原始波形与完整工具输出仍按版次保存。

| 编号 | A 版 | B 版 | 结论 |
| --- | --- | --- | --- |
| BUS-01 | SDA 上升 350 ns | 200 ns | 对 300 ns 上限，裕量增加 150 ns，超限消除 |
| BUS-02 | SCL 高电平 700 ns | 500 ns | 对 600 ns 下限，裕量减少 200 ns，新增超限 |
| PWR-02 | 通过 | 未包含 | 缺少检查，需恢复电源阶跃复测 |

### 定义可比的检查

- 保持 id 与检查对象一一对应。按 id 匹配检查，再按 path 匹配指标，展示名称与顺序可变。点分路径与等价的数组路径可互换。每个检查中同一路径只列一次。
- 默认比较完整 args。若每版更换采样文件，在两版检查里都加 `"input_indices": [2]`，示例中 2 指 args 从零计数的第三项，即 --scope 后的 CSV 路径。只声明可替换的测量输入。保持端口映射、门限、分析设置和参考面一致。输入位置声明仅影响对比，不影响 project.py 的运行。
- 工具、参数、routes、source、指标路径集合、单位或上下限不同，标记 changed，跳过差值计算。用 source 记录判据版本。脚本只比较报告保留的配置和观测量，无法从文件名核实设备校准、测试条件及模型的一致性。请逐项核对 evidence，尤其是采样范围和工况。判据变化后可对保存的原始数据用统一计划重跑。
- 对报告中带有 z0_ohm 的工具，同时比较参考阻抗。即使 S2P 路径没有变化，50 Ω 和 75 Ω 的结果也会标记 reference_ohm 变化。带 receiver 配置的 EMI 预扫按 frequency_hz 的顺序记录每个有效点的实际驻留时间 receiver_dwell_ms。任一点驻留时间变化都要先复核，即使两次都达到最低要求且最差频点没有变化。旧报告缺少该字段时，应使用同一版本工具重跑原始记录。
- 对 input_from 关联的检查，同时比较来源 ID、来源分析参数和指标判据、导出频率及各频点有效状态。对 PWM 触发检查还比较上游分档边界及验证通过的刻度表。上游配置、刻度表或频率覆盖变化时不计算下游差值。来源记录缺失、执行异常或任一版覆盖不全时，不声明超限已消除。
- 差值一律为新版减原版。裕量为正表示有余量，裕量变化为负表示余量变小。双边限值取离越界最近的一侧。没有限值的指标仅显示观测值差，缺失数值不补零。单个指标跨越限值时会单独标注，即使整项持续超限也能看到。
- 退出码按优先级判读。2 表示输入异常或新版有执行错误，1 表示新版仍有超限（含新增检查），3 表示没有已知超限但有缺项、定义变化、无法判定的转换或新版证据不足，0 表示新版全部满足且没有上述待复核项。新增且通过的检查可以返回 0。原版执行失败而新版满足时仍需复核原始基线。

### 把 PCB 联合工况纳入项目报告

将下面的检查加入与示例 project.json 同目录的计划。层名 B.Cu 自带小数点，使用数组路径保留完整层名。需要同时查看阻抗和尺寸裕量，避免只从阻抗判断当前截面。

```json
{
  "id": "SI-GCPW",
  "name": "底层共面波导工艺裕量",
  "tool": "impedance",
  "args": ["../../ee-pcb-layout/assets/stack_joint.json"],
  "evidence": "均匀截面模型与合成联合工况",
  "source": "演示要求 50 ± 6 Ω，成品线宽至少 195 µm，单侧间隙至少 140 µm",
  "metrics": [
    {"path": ["layers", "B.Cu", "current", "margin_ohm"], "unit": "Ω", "label": "阻抗裕量"},
    {"path": ["layers", "B.Cu", "current", "finished", "width_um", "margin"], "unit": "µm", "label": "线宽裕量"},
    {"path": ["layers", "B.Cu", "current", "finished", "gap_um", "margin"], "unit": "µm", "label": "侧隙裕量"}
  ]
}
```

预期当前线宽裕量为 −5 µm，检查项超限。将样例另存为新文件，将标称线宽改成 210 µm 并改用新路径，线宽裕量为 +5 µm，检查项满足。参见[截面参数和适用边界](../../ee-pcb-layout/references/impedance.md#按板厂联合工况选线宽)。

### 记录测试券判读结果

以下检查可加入与示例 project.json 同目录的计划。每张券的窗口、取值规则、原始 CSV 路径和缺测原因见结果 JSON 的 data.coupons。此例故意含一个超过上限的峰值，预期最差裕量 −1 Ω。缺测与超限并存时仍要补测。详见[测试券判读方法](../../ee-pcb-layout/references/impedance.md#批量判读-tdr-测试券)。

```json
{
  "id": "PCB-COUPON",
  "name": "测试券阻抗包络",
  "tool": "coupon",
  "args": ["../../ee-pcb-layout/assets/coupon.json"],
  "evidence": "合成波形，窗口 0.3–0.9 ns",
  "source": "演示要求 50 ± 5 Ω，按窗口极值判定",
  "metrics": [
    {"path": "minimum_margin_ohm", "label": "最差裕量", "unit": "Ω"},
    {"path": ["coupons", "P01-A", "mean_ohm"], "label": "时间均值", "unit": "Ω"}
  ]
}
```

### 导出测试券复测清单

从仓库根目录执行。首条命令预期返回 3，仍会写出报告。第二条命令读取报告生成 CSV，请使用尚不存在的输出路径。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/coupon-project.json --out reports/lot
python3 ee-sim-verify/scripts/retest.py reports/lot.json --coupons --out reports/lot-retest.csv
```

- [示例计划](../assets/coupon-project.json)中峰值的不确定度区间覆盖上限。报告显示待判定的券号。[判据说明](../../ee-pcb-layout/references/impedance.md#读数靠近限值时如何处理)给出了边界取舍。不要给两种裕量指标另设 min 为 0，除非项目明确要求将跨界也判为超限。
- `--coupons` 按检查和券号独立列出明确超限、测量区间跨界及波形覆盖不足的记录。source_path 由测试券计划目录和波形路径合成，相对路径以原项目计划目录为基准。CSV 保留层、窗口、最大采样间隔、规则、限值、U 和两种裕量。缺测时裕量留空。检查执行异常时在 unresolved 中标记并返回 3。成功导出返回 0，仅表示清单生成成功。
- 跨界时优先核对测量链、参考件和 U 的适用性，缺测时补足窗口及采样密度。重新测量后保留原始报告并用新前缀复跑。compare.py 会检查同一券号的层、窗口、最大采样间隔、规则、目标、公差及 U。修改这些值会标为 coupon_criteria 变化。波形路径可以变，测试券和实物的对应关系仍需人工核实。
- 此模式仅处理当前报告中的 coupon 检查。频率补测另用默认模式，`--align-with` 只用于频率对齐。

### 复数采样到发射功率报告

[合成三音项目](../assets/iq-project.json) 以 iq 为上游，spectrum 的 input_from 指向 IQ，args 只填信道配置。项目会自动传递当次生成的密度 CSV，并把内容保存在上游结果的 export_csv。下游 source_path 指向原始采样。单独运行 `--only TX` 时也会重算 IQ。信道判据和采集配置分开保存，比较时核对采样数、窗函数、重叠、幅度约定、积分频格和信道定义。参见[复包络标定及样例结果](../../ee-rf/references/spectrum.md#从-iq-电压得到双边功率谱)。

IQ 的通过状态只表明功率归一化和导出复核成功。某信道积分为零时无法据此判定无限大的邻道抑制，需检查采集链、量化和噪底。应结合下游信道覆盖、功率和泄漏判据使用。

### ADC 固定计划与采集记录联查

[示例计划](../assets/staircase-audit.json) 中 staircase_plan 计算固定采样次数，staircase 通过 input_from 接收本次规划结果。下游 args 保留实测文件、设定点偏差、最大搜索步长、输入误差和迟滞限值，省略 --plan 及上游已确定的统计设置。参见[记录匹配规则](../../ee-analog-precision/references/histogram.md#对照固定计划核查实测记录)。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/staircase-audit.json \
  --only ADC-READ --out reports/adc-audit
```

预期自动运行 ADC-PLAN，得到每阶 34 次、最低 28 票。示例数据每阶只有 3 次，ADC-READ 标为证据不足，项目退出 3。若采样次数搜索无解，上游超限且下游标为证据不足。版本比较会核对原计划与设定点容差，避免用更少的实际采样阶数放宽统计门槛。

### 导出 I/Q 单音复测清单

在仓库根目录先生成[跨频偏报告](../assets/iq-sweep.json)，再从保存的 JSON 导出。第一条预期返回 1，第二条预期返回 0。导出成功仅表示复测任务已列出，原始超限仍需处理。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/iq-sweep.json --out reports/iq
python3 ee-sim-verify/scripts/retest.py reports/iq.json --iq --out reports/iq-retest.csv
```

| 原因 | 射频频率 | 有符号基带偏移 | 操作 |
| --- | ---: | ---: | --- |
| missing_capture | 2 400 126 250 Hz | +126 250 Hz | 补采此前缺失的单音 |
| outside_limit | 2 400 321 250 Hz | +321 250 Hz | 复查源和增益，独立复测已超限的单音 |

- --iq 只处理 iq_sweep 检查。使用未占用的 CSV 路径，脚本只读取报告，不会打开原始录制、控制仪器或更新计划。通用模式遇到 I/Q 扫频检查会返回 use_iq_mode，以免误把 JSON 配置当作录制文件。
- stage 区分 calibration 和 verification。校正矩阵条件数过大或标定信号不可用时，先处理唯一的标定请求，再用新系数重跑所有验证记录。原数据仍可用时无需逐点重新采集。无效标定、执行错误、无法实现的必测频率等会使导出返回 3，查看 unresolved 和已生成的 CSV。
- 先核对中心频率、采样率、目标 IRR、镜像比误差以及 calibration_sha256。plan、source_path 和 calibration_path 沿用报告中的原始路径，相对路径以项目计划目录为基准。没有旧记录时 source_path 为空。SigMF 另保留数据文件、通道、采集段、首个样点和长度，原始样点编号从零开始。
- 同一频率有多项质量问题时用 + 连接。rail_samples+residual 表示触及量程端点且拟合残差过大，应先查增益、削顶和实际频偏。uncertainty 需要检查误差界限与测量链，仅重复采集未必能缩小不确定度。
- 项目额外必测点与最大频率间隔生成 required 和 gap 请求。计算间隔时计入将要补测的频点，避免重复安排。若自动加密恰好落在中心频率，改为两侧各取一点。显式要求零频偏、奈奎斯特边界或带外时需先修订计划。复测时将新频偏和文件写回 targets，再运行项目验证覆盖情况。

### 导出放大器稳定性补扫清单

从仓库根目录执行。第一条命令预期返回 3，第二条预期返回 0 并生成三行请求。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/stability-resweep.json --out reports/resweep
python3 ee-sim-verify/scripts/retest.py reports/resweep.json --out reports/resweep.csv
```

- `retest.py` 同时读取稳定性工具的 `--max-gap-hz` 和工程 `sweep`。缺失的频带端点标记为 `band_edge`。先合并端点、必测频点与已有频点，再按最严格间隔补齐内部缺口。示例中新增 1.2、1.5 和 2.1 GHz。
- 用 `--align-with` 对齐两份工程报告时，若另一版在该点的主判据或受限端接判据失败，本版未采集该点，标记为 `peer_failure`。两版已有的直接采样点不会重复请求。补扫清单仅解决覆盖问题，不能代替失败原因分析。
- 若共同频点超出显式设置的分析频带，返回 3 并提示 `incompatible_stability_band`。先统一频带再生成清单。旧报告缺少必要的分析范围时，`missing_stability_coverage` 提示需要重跑工程。若单项预计需新增超过 100000 个内部间隔点，返回 3 并提示 `use_segmented_sweep`，请结合报告的分段计划和工程必测点设置仪器。该限制仅针对逐点 CSV 导出。
- 复测后用实际的 S2P 重新运行工程与清单生成命令。确认新增请求为零且没有未解决项，再独立检查主判据和受限端接判据。CSV 中的文件路径相对原工程配置解析。

### 按仪器频率步进生成复测 CSV

生成上一节的 resweep.json 后，从仓库根目录执行以下命令。示例刻意采用较粗的 200 MHz 步进，便于人工复核。

```sh
python3 ee-sim-verify/scripts/retest.py reports/resweep.json --frequency-step-hz 2e8 --out reports/grid-step.csv
```

- 普通频率计划支持 `--frequency-step-hz`，可和 `--align-with` 一起使用。数值必须有限且大于零，默认新增频率为该步进的非负整数倍。可指定起点与上限，I/Q 和测试券模式不使用该参数。只有新增请求受限，已测的 900 MHz 数据仍可作为间隔起点。
- 按最大间隔 300 MHz，原计划中的 1.5 GHz 和 2.1 GHz 无法直接设置。重新规划得到 1.2、1.4、1.6、2.0 和 2.2 GHz。每次选取当前间隔可到达的最远刻度，保留原始端点。用导出的实际测量频率复跑，检查所有相邻间隔。
- 对 `required_hz` 按 `tolerance_hz` 的闭区间匹配，已测点和新刻度均可参与，同一检查的一次匹配不能复用频点。先按频率顺序分配，再去掉冗余请求。计划不保证两版合并后的总请求数最少。
- 无法覆盖必测目标时返回 `instrument_target`，无法填补过宽间隔时返回 `instrument_resolution`，明确要求对齐的频点或带边无法设置时返回 `instrument_anchor`。这三种情况返回 3。不会把指定带边或另一版的失败频点四舍五入，CSV 中可能保留其他可执行请求，务必同时查看标准输出的 unresolved。单项预计补入超过 100000 个间隔点时改用分段扫频。

#### 起始频率和仪器可调范围

`--frequency-start-hz` 指定第一个可用频率，默认 0 Hz。`--frequency-stop-hz` 是包含端点的上限，省略时不设上限。两个选项均需配合 `--frequency-step-hz`。新增频点必须等于起点加上步进的非负整数倍。若仪器以全局固定刻度工作，起点应填量程内的第一个实际刻度。上限可以落在两刻度之间。标准输出的 `instrument` 保留三项设置。

```sh
python3 ee-sim-verify/scripts/retest.py reports/resweep.json --frequency-step-hz 2e8 --frequency-start-hz 1.1e9 --frequency-stop-hz 2.15e9 --out reports/offset.csv
```

示例新增 1.1、1.3、1.5 和 2.1 GHz。已有的 900 MHz、1.8 GHz 和 2.4 GHz 都可以沿用。把上限降至 2.09 GHz 后，最高可调频点变为 1.9 GHz，与已有的 2.4 GHz 相隔 500 MHz，超过允许的 300 MHz。工具提示 `instrument_resolution`，返回 3。若两版对齐需要在另一台仪器上重测量程外的已有点，则提示 `instrument_anchor`。未指定第二台仪器的参数时，两份报告沿用相同的仪器设置。

#### 两台仪器使用不同频率刻度

用同一份合成数据模拟两台仪器的初始记录。先按上文生成 reports/resweep.json，再执行以下命令。第一条预期返回 3，第二条返回 0。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/stability-resweep.json --out reports/resweep-b
python3 ee-sim-verify/scripts/retest.py reports/resweep.json --align-with reports/resweep-b.json --frequency-step-hz 1e8 --peer-frequency-step-hz 1.5e8 --out reports/dual-grid.csv
```

- 第一份报告用 `--frequency-step-hz`，第二份报告用 `--peer-frequency-step-hz`。第二台的 `--peer-frequency-start-hz` 默认为 0，`--peer-frequency-stop-hz` 默认无上限。CSV 的 report 列指明负责补采的报告，按报告和 source_path 分配仪器任务。
- 两版都缺少的新频点从两台仪器的共同刻度中选择。示例中 100 MHz 和 150 MHz 步进每 300 MHz 相交一次，输出六行，每台各补 1.2、1.5 和 2.1 GHz。标准输出的 instrument、peer_instrument 和 common_instrument 分别给出两台仪器和共同网格的设置。
- 若 A 版已有 100 MHz 的失败点，只有 B 版需要补测，则只检查 B 仪器能否设置 100 MHz。即使两台仪器没有共同刻度，仍可能完成这种对齐。若两边都需要新点且没有共同刻度，unresolved 提示 `no_common_frequency`。有共同刻度但间距或量程不够时，沿用 `instrument_resolution` 或 `instrument_target`。必须同时核对退出码、未解决项和清单。
- 这一步只检查频率可达性。两台仪器还应分别核实参考面、校准、功率、带宽与重复性。先用相同标准件和共同频点复核测量链，再解释不同版本之间的差值。

### 把复测清单转换为分段扫频表

参考 [Keysight E5063A 分段扫频设置](https://helpfiles.keysight.com/csg/e5063a/measurement/optimizing_measurements/performing_a_segment_by_segment_sweep_segment_sweep.htm) 核对仪器的起止频率、点数、中频带宽、源功率与延时。下面输出通用参数表，未包含具体仪器的命令或校准设置。

按上节生成 dual-grid.csv 后，从仓库根目录执行。输出路径须为新文件。201 点和 16 段是演示参数，实际按仪器与测试计划设置。

```sh
python3 ee-sim-verify/scripts/segments.py reports/dual-grid.csv --max-points 201 --max-segments 16 --out reports/dual-segments.csv
```

| 模式 | 起点 | 终点 | 点数 | 步进 |
|---|---:|---:|---:|---:|
| linear | 1.2 GHz | 1.5 GHz | 2 | 300 MHz |
| spot | 2.1 GHz | 2.1 GHz | 1 | 0 |

- 两台仪器各有表中两行，按 report 和全局 batch 编号分开。CSV 频率一律以 Hz 表示。`--max-points` 限制每段的点数，`--max-segments` 限制每批段数，单点也计一段。批内 segment 从 1 开始。若仪器另有每批总点数上限，用 `--max-batch-points` 指定，单点也占一个点。
- 按 check_id、report、stage、file、reason 和 source_path 分组，各组单独分批。只合并排序后相邻且等间隔的点。省略总点数限制时，先最小化段数，再减少单点数。逐段展开复核频率，不补入原清单外的新点。重复请求或不合法的频率返回 2。仅支持普通频率复测 CSV。
- `spot` 需要安排单点测量。若仪器的分段模式不支持单点，按设备手册单独采集。不要把单点扩成一个未核对的频段。扫频前确认每批的功率、带宽、端口设置和校准范围。工具不会连接仪器或推断这些参数。
- 先检查上一步 retest.py 的退出码与 unresolved。分段程序只处理 CSV 中实际存在的请求，成功生成表格或清单为空都不能证明原计划没有未解决项。采集完成后按实测频率重跑工程验收。

#### 限制每批总点数

从同一份清单重新生成表格，下面特意将每批限为 2 点以展示分批行为。每台仪器的两点线性段和一个独立频点分别放入两批，共四批。各批的 segment 从 1 重新编号。

```sh
python3 ee-sim-verify/scripts/segments.py reports/dual-grid.csv --max-points 201 --max-segments 16 --max-batch-points 2 --out reports/dual-capped.csv
```

在每组频点按升序连续分批的前提下，工具优先减少批次。先尝试将最少段数的方案按容量装入各批，再计算按最长可行前缀分批的方案。后者可以重新切段，因为任一合法批次的连续子区间也符合容量限制，取最长前缀不会增加后续所需批次。批次数相同时，在这两个方案之间优先选择总段数较少、其次单点较少的方案。未对所有同批次数方案穷举次级目标。

例如 12 个等间隔点，每段最多 4 点，每批最多 2 段且最多 6 点。原先三段各 4 点，需要 3 批。改成每批一段 2 点和一段 4 点后，只需 2 批。实际操作时还要核对每批的校准设置和数据拼接顺序。

### 核对分段扫频回读与漏点重测

先按上节生成未设置每批总点数上限的 dual-segments.csv，使用 [合成频率回读](../assets/segment-readback.csv) 核对六个计划点。第一条命令预期返回 3，第二条返回 0。输出清单和分段表须使用新路径。

```sh
python3 ee-sim-verify/scripts/audit_segments.py reports/dual-segments.csv ee-sim-verify/assets/segment-readback.csv --tolerance-hz 0.1 --retry reports/missing.csv > reports/readback.json
python3 ee-sim-verify/scripts/segments.py reports/missing.csv --max-points 201 --max-segments 16 --out reports/missing-segments.csv
```

1. 把仪器导出的频率轴整理为 UTF-8 CSV，必需列为 batch 和 hz。按原计划的全局批号填写 batch，每行一个实测频率，保留每批原始顺序。可附加 segment、report、stage、source_path、check_id 核对段号与来源。只提供批号和频率时，若两批频率相同，工具无法发现对调。原始 S 参数和校准信息仍需单独保存。
2. `--tolerance-hz` 默认为 0，允许偏差含边界。同一批内相邻计划点的容差窗口不能相交，避免一个读数对应多个目标。逐点匹配使用十进制频率，JSON 中的频率和偏差为字符串。每批 worst 给出最大绝对偏差对应的行号及有符号差值，正值表示读数偏高。
3. 示例第一批第一个频点偏高 0.1 Hz，恰好满足容差。第二批第一段漏测 1.5 GHz，故只匹配五点。missing.csv 保留原报告和源文件信息，重新分段后仅含一个 spot 请求。新清单的批号重新起算，合并回读时按原批次和频率映射回原计划。
4. 全部匹配返回 0。未知批次、段号或来源错误、同批重复或乱序、额外频率返回 1。文件格式、容差或分段参数错误返回 2。仅有漏点或计划为空时返回 3。一次最多展开一百万个计划点。先核对 issues，再决定是否执行漏点清单。单独的多测、乱序或重复可能不会产生补测请求。
5. 回读检查只验证频率与可用的来源字段。补测后仍须用实际测得的复数 S 参数运行工程计划，复核稳定性、校准和工作条件。

#### 自动归并多轮补测

使用上节输出的 missing-segments.csv 和 [合成补测回读](../assets/segment-supplement.csv)，从仓库根目录执行。预期返回 0。

```sh
python3 ee-sim-verify/scripts/audit_segments.py reports/dual-segments.csv ee-sim-verify/assets/segment-readback.csv --tolerance-hz 0.1 --supplement reports/missing-segments.csv ee-sim-verify/assets/segment-supplement.csv > reports/recovered.json
```

- 保留原计划和原回读，按时间顺序重复追加 `--supplement 补测分段表 补测回读`。每轮回读使用该轮的批号与段号。补测计划只能包含当前尚未匹配的目标频率。检查编号、报告路径、输入角色、文件、原因和来源路径须与原请求一致，频率容差只应用于回读值。已完成点重复提交或来源不符会拒绝该轮，返回 2。
- 示例中补测第 1 批第 1 段读到 1499999999.95 Hz，与目标相差 −0.05 Hz，归入原第 2 批第 1 段。JSON 的 supplements 逐轮记录输入路径、恢复的点与剩余数量，restored 保留原批号和段号、重测批号和段号、原始行号及频差。
- 若仍有缺失，可加 `--retry 新文件.csv` 只导出归并后的剩余请求。原始和补测期间的记录异常都会保留，不能仅凭 matched 的总数判定通过。核验期间不修改任何原始测量文件，不合并复数 S 参数。

### 逐频对比放大器稳定性

从仓库根目录运行下列命令，均预期返回 1。示例沿用相同的频点、参考阻抗、端接条件和判据，交换合成数据中两个频点的 S 参数，演示失败总数不变时怎样定位变化。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/stability-a.json --out reports/rf-a
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/stability-b.json --out reports/rf-b
python3 ee-sim-verify/scripts/compare.py reports/rf-a.json reports/rf-b.json --out reports/rf-change
```

两版主判据各有一个未通过点，整项仍为持续超限。A 版在 100 MHz 未通过，B 版在 900 MHz 未通过。对比报告的 `stability.criteria` 按下表分开列出新版新增、两版持续及新版不再属于此类的频点。

| 字段 | 检查范围 |
|---|---|
| overall | 主判据，包含无条件稳定性和额外 μ 要求 |
| unconditional | 无条件判据未通过 |
| mu_floor | 无条件判据通过但未达到额外 μ 下限 |
| bounded | 指定源和负载反射范围内的端接检查 |

各类的 `regressed_hz`、`persistent_hz`、`resolved_hz` 只描述该类。若无条件判据恢复而 μ 仍不足，该点继续出现在 overall 的持续失败列表。改动频率网格、配置或出现不完整记录时，不计算逐频转换。`removed_hz` 和 `added_hz` 记录两版频点集合差，各类 `unmeasured_hz` 列出新版未复测的旧失败频率。补测时按原参考面、偏置和温度复核。Markdown 每类最多显示五个频点，完整列表见 JSON。

## 从背钻切片复跑四端口回读

在仓库根目录执行下列命令。计划使用合成数据，运行目录中不需要事先准备中间文件。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/backdrill-project.json \
  --only READBACK --jobs 3 --out reports/backdrill
```

[计划文件](../assets/backdrill-project.json) 中的 input_from 依次传递两种数据。

1. SECTION 用 backdrill 检查指定样板的两个孔端，把完整的 JSON 结果交给 MODEL。只有同一块板上有完整配对时才生成模型。缺一侧时报告证据不足，未声明的样板或无法唯一确定的配对按输入错误处理。
2. MODEL 用 stub_pair 扫描指定频带，按 --export-case worst 将峰值对应的固定长度组合写入临时 S4P。报告 JSON 的 MODEL 结果中保留 export_s4p 文本，供复核。不要在计划中同时指定 --touchstone。
3. READBACK 用 skew 从四端口文件重新计算模式转换。端口按近正、近负、远正、远负自动设置为 1 2 3 4。完整覆盖导出频带时，readback_delta_db 为回读最大 SCD21 减去对应导出组合的最大 SCD21。示例容差为 ±0.000001 dB。若只复核子频带，差值留空，需单独制定子频带判据。

回读默认配对极性来自 MODEL 的 --nets，先正后负。若改用 center，比较对象为中心长度组合。不要用中心模型的回读差值判断其他公差组合。示例的峰值上界与下界见 MODEL，READBACK 只复核固定几何的导出数据。两者来自同一理想模型，不能计为独立的实板测量。复跑时程序重新生成依赖数据，旧报告只用于选择检查项。
