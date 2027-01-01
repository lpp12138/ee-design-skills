# EMI 预扫与复测

## 先确定比较对象

从适用规范和项目要求抄录版本、设备类别、端口、频段、测试距离、检波器、测量带宽、驻留时间、限值和单位。每种组合独立保存。保留仪器原始文件、校准数据和现场照片。规范不明时只报告工况差异和待复测点。

- **传导发射**。参考 [Keysight 预符合性基础，图 5](https://www.keysight.com/zz/en/learn/hubs/manufacturing-test/fundamentals-of-emc-pre-compliance.html)，按端口要求配置人工网络（如 LISN）、限幅器和接收机。记录参考平面、线束走向、供电、负载和被测导线。分别保存各导线数据。按仪器和附件校准表折算至指定测量面，传导电压用 dBµV，不能加天线因子。
- **辐射发射**。参考 [Tektronix EMCVu，图 14–15、19](https://www.tek.com/en/documents/application-note/emi-pre-compliance-testing-and-troubleshooting-tektronix-emcvu)，按规定距离布置校准天线，记录高度、极化和样机方位。先关机记录背景，再开机测量，改板后复用同一布置。与背景重合的峰标为待分辨，可在屏蔽环境复测。两条对数曲线的差值表示相对变化，不能直接当作设备独立发射场强。

## 校正幅值

按 Tektronix 图 14 的测量链，接收机原始读数为 dBµV 时，逐频点计算场强。电缆与衰减器用正损耗，前放用正增益，天线因子单位为 dB/m。

> 场强（dBµV/m）= 读数 + 天线因子 + 线缆损耗 + 外部衰减器损耗 − 外部前放增益

例如同频点读数 42、天线因子 15、线损 2、外部衰减 6、前放增益 20，结果为 45 dBµV/m。若该工况的示例限值是 47 dBµV/m，物理裕量为 +2 dB。若项目另要求 3 dB 余量，则还差 1 dB。两个判断分开报告。核对仪器已启用的修正项，避免重复计入。校准曲线范围之外的频点标为未覆盖。

## 从快扫到定点复测

1. 用峰值检波和最大保持覆盖待测工作周期，包含启动、周期唤醒和突发通信。对间歇信号增加观测时间，改变扫速并复查峰值是否稳定。参见 [Rohde & Schwarz 预扫调试笔记，图 8](https://cdn.rohde-schwarz.com/pws/campaigns/rsa/Rohde_Schwarz_Precompliance_EMI_Debug_AppNote_V1.pdf#page=11)。
2. 按修正后裕量从小到大排序。相邻超限样点归为候选频段，保留各段最差点、限值跳变两侧和接近限值的点。频率步进太大可能漏峰，局部加密重扫。
3. 用规定的接收机滤波器、检波器和驻留时间复测。核对带宽的定义，例如 CISPR 6 dB 滤波器与同标称值的 3 dB 滤波器响应不同。峰值、准峰值、平均值分表比较，不能用一个固定差值互换。参见 [R&S ESR 手册，查找 Filter Type 和 3 dB Bandwidth](https://www.rohde-schwarz.com/in/manual/rs-esr-user-manual_78701-28851.html)。
4. 对候选峰逐项记录频率、工况、原始值、修正明细、限值来源、裕量、背景重叠和复测结论。每次只改一个变量，检查原峰下降时其他频段是否出现新峰。预扫结果只用于设计迭代和安排复测。

## 把仪器 CSV 变成复测清单

在技能目录执行。所有示例频点和限值均为合成数据，不代表特定标准。

```sh
python3 scripts/prescan.py assets/prescan.csv assets/prescan.json --reserve-db 3 --csv corrected.csv
```

[示例配置](../assets/prescan.json) 可按下表修改。每次只处理一个工况和一个检波器。文件需为 UTF-8，频率严格递增，使用小数点。

| 字段 | 含义 |
| --- | --- |
| setup | 写明标准与版本、工况、检波器、带宽、端口或距离与极化，原样进入报告 |
| skip、delimiter | 跳过表头前的物理行数，默认 0。分隔符默认逗号 |
| frequency、scale_hz、reading | 频率列名、换算到 Hz 的乘数、读数列名。输入读数用 dBµV 或已修正的目标单位，不能直接填 dBm |
| unit | 最终单位 dBuV 或 dBuV/m |
| corrections | 每项可填常数或按 Hz 递增的 [频率, 数值] 列表，表内按线性频率插值。antenna_factor、cable_loss、attenuator_loss 和带符号的 transducer_correction 相加，preamp_gain 相减。仪器完成全部修正时填空对象 {} |
| limits | 每段为 [下界 Hz, 上界 Hz, 左端限值, 右端限值, 频率轴]。linear 使用线性频率，log 使用对数频率。两端均包含，重叠频点取最低限值。按实际条款核对边界归属 |

示例的 60 MHz 读数为 50，修正后为 50 + 12 + 2 + 3 − 20 = 47 dBµV/m。该点处于两个频段交界，取 44，得到 margin_db = −3 dB。再扣除项目预留 3 dB 得到 remaining_db = −6 dB。120 MHz 恰好保留 3 dB，满足预留。above_limit 是超出原限值的样点数，below_reserve 是达不到预留的样点数。retest 按连续不足的样点分组，各组按最小剩余裕量排序，分组边界不代表实际占用带宽。

预留满足返回 0，低于预留返回 1。校准或限值未覆盖时返回 2，并在 JSON 的 unrated 列出未评级样点。输入格式错误也返回 2，错误说明写入标准错误流。--csv 只导出已评级行，限值列未扣除预留。若返回 partial，保留完整 JSON，先补齐缺失数据再判定。没有采样的频率不会自动判定，也不会自动添加漏测频段。

在包含 ee-sim-verify 的仓库中，完整覆盖时可用以下命令独立核对最小裕量。输出 CSV 会替换指定路径，使用单独的新文件名。

```sh
uv run ../ee-sim-verify/scripts/check.py emi corrected.csv --limit -3
```

## 核对接收机设置与漏扫频点

按 [Rohde & Schwarz 预扫说明第 5 页](https://cdn.rohde-schwarz.com/pws/campaigns/rsa/Rohde_Schwarz_Precompliance_EMI_Debug_AppNote_V1.pdf#page=5) 核对步进扫描使用的带宽和检波方式。把目标条件与仪器实际导出的设置分开。以下合成参数只演示软件行为，实际测量按适用条款和工作周期设置。

在[配置文件](../assets/receiver.json)中加入 receiver，columns 映射[实测记录格式](../assets/receiver.csv)的三列。detector 与去掉两端空白的仪器标签精确匹配，rbw_hz 按 Hz 相等比较，dwell_ms 按毫秒与 min_dwell_ms 比较，等于下限可接受。每个文件使用一组要求。设备在不同频带切换设置时，按频段拆分文件。若导出只有幅度列，应另查仪器保存的设置，省略 receiver 会跳过逐行核对。不要把计划值填入实测列。

列名缺失、重复或数字格式损坏属于输入错误。已声明的设置列出现空白或不符时，程序保留原始值和 observed、receiver_issues，计入 receiver_rejected，切断相邻异常分组，并从裕量计算和修正 CSV 中排除。此时预扫返回 2 和 partial。原始超限风险仍需复测，不能把排除的点视为满足。有效样点的最小裕量不代表整段覆盖情况。

从仓库根目录复跑以下[项目样例](../../ee-sim-verify/assets/receiver-project.json)。第一条预期返回 3 并保留报告，第二条预期返回 0。使用新的输出路径。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/receiver-project.json --out reports/input-a
python3 ee-sim-verify/scripts/retest.py reports/input-a.json --out reports/input-a-points.csv
```

| 待补采位置 | 原因 | 处理 |
| --- | --- | --- |
| 154、158、162 kHz | receiver_settings | 依次复核检波器、带宽、驻留时间，按要求重采 |
| 170 kHz | gap | 在 166 和 174 kHz 之间补点，满足示例最大步长 4 kHz |
| 178 kHz | required | 补上界端点 |

项目的 sweep.required_hz 指定必须直接测量的频率，max_gap_hz 检查相邻间距。单独运行 prescan.py 仅检查已有行。缺修正数据或限值时，复测计划以 missing_correction_or_limit 提示先补资料，已有且设置正确的点无需仅为此重采。若不合格设置和校准缺失同时出现，两件事都要处理。完成复测后用新前缀重新运行项目。compare.py 核对报告内保存的完整预扫配置，修改同一路径下的判据也会提示 prescan_profile 变化。

## 对照开机谱与关机背景

参见 [Tektronix 汽车 EMI 预扫笔记图 6](https://download.tek.com/document/Automotive%20EMI-EMC_App-Note_37W-61461-0.pdf#page=5)。在相同布置和接收机设置下，先关机采集环境与测量系统背景，再开机采集总读数。记录两次时间、线束、天线、端接和仪器设置。关机改变端接或干扰随时间变化时，应在受控环境再做对照。

从 ee-power-emi 目录运行。两个文件共用配置和校准链，背景余量由项目自行约定。示例采用合成数据，预期直接运行返回 2 和 partial。

```sh
python3 scripts/prescan.py assets/dut-on.csv assets/receiver.json --reserve-db 3 \
  --ambient assets/dut-off.csv --ambient-headroom-db 6 --svg paired.svg
```

![合成开机谱与关机谱，154 kHz 开机超限且背景偏高，158 和 162 kHz 无有效背景](../assets/ambient.svg)

使用 `--svg` 指定独立的 .svg 路径，已有同名输出会被替换。蓝色为开机、绿色为关机，红色点圈表示开机剩余裕量为负，橙色点圈表示背景超过门限。限值和两档预留按采样点标记，仅连接相邻等值门限。鼠标悬停在原始 SVG 的样点上可查看频率、修正后电平和对应裕量。频率跨度达到十倍时采用对数横轴。

曲线连接线仅辅助辨认样点。开机未评级或关机无法配对时中断相应曲线。两份文件都没有记录的频点无法从图中识别，仍需项目 sweep 检查。底栏每类至多显示前两个频率，完整清单见 JSON。仅提供开机数据也可绘图。

- 按 Hz 精确配对已评级开机点，不插值背景。若提供 receiver，关机记录需满足配置，同时检波器、RBW 和驻留时间与开机记录相同。两次扫描即便都满足最短驻留时间，实际时长不同也要复核。缺少 receiver 时 ambient.receiver_checked 为 false，需人工核对。
- 背景门限等于当前频点限值减项目预留，再减要求的背景余量。背景读数等于门限时通过。示例门限 50 − 3 − 6 = 41 dBµV。154 kHz 开机 51 dBµV，保留开机剩余裕量 −4 dB。关机 49 dBµV，高出背景门限 8 dB。on_minus_off_db 的 2 dB 只表示两次读数差，无法单凭它计算设备自身发射或确定来源。
- ambient.worst 只比较设置一致且有同频背景的点。ambient.issues 另列背景过高、缺测与设置不符。存在任一问题即标记 partial。above_limit、below_reserve、worst、retest 和 --csv 仍保留开机结果。导出的开机 CSV 不含背景判定，必须同时保留 JSON。
- 背景充足也无法证明某个峰来自设备。可改变设备工作模式、在屏蔽环境重测、用近场探头定位并检查变化是否跟随设备。预扫用于筛查，不能替代正式合规测试。

### 从项目生成配对复测表

从仓库根目录运行[合成项目](../../ee-sim-verify/assets/ambient-project.json)。项目报告保留开机超限与背景证据不足，返回 1。生成清单返回 0。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/ambient-project.json --out reports/paired
python3 ee-sim-verify/scripts/retest.py reports/paired.json --out reports/paired-points.csv
```

| 频点 | 原因 | 补测对象 |
| --- | --- | --- |
| 154 kHz | ambient_high | 改善环境后重测 input 和 ambient |
| 158 kHz | ambient_missing | 缺失的 ambient |
| 162 kHz | ambient_settings | 将 ambient 的驻留时间从 10 ms 改为与开机一致的 12 ms 后复测 |

清单共四行。补采时确认原开机记录仍可与新背景比较，否则重新成对采集。对新增扫描频点，清单按两份文件各自的可用频点选择补采对象。若仅有背景问题且开机裕量满足，项目返回 3，待补齐后再判定。

## 改变接收机内部衰减后复扫

依据 [Keysight《Spectrum Analysis Basics》第 91 页](https://www.keysight.com/content/dam/keysight/en/doc/gate/application-notes/5952-0292.pdf#page=91)，提高仪器内部输入衰减，观察疑似失真产物的显示电平是否发生变化。固定被测设备、供电、线束、外部附件、接收机前放与工作模式。确认两次 CSV 均为已补偿内部衰减的输入折算读数。不要把内部衰减再次加到 corrections.attenuator_loss，该项用于未补偿的外部衰减器。

[配置示例](../assets/attenuation.json) 要求两次扫描分别为 10 和 20 dB 内部衰减，允许变化 1 dB。这些都是演示值，需按现场重复性、噪底和测量不确定度确定。频率逐点精确配对，要求两次检波器和 RBW 符合配置，驻留时间一致且达到最小值。若同时使用关机背景，背景文件使用原扫衰减。以下命令从仓库根目录运行。

```sh
python3 ee-power-emi/scripts/prescan.py ee-power-emi/assets/attenuation-base.csv ee-power-emi/assets/attenuation.json --attenuation-repeat ee-power-emi/assets/attenuation-repeat.csv --reserve-db 3 --svg attenuation.svg --attenuation-csv paired.csv
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/attenuation-project.json --out att
python3 ee-sim-verify/scripts/retest.py att.json --out att.csv
```

- 在 154 kHz，复扫读数减原扫读数为 −7 dB。保留原扫 49 dBµV 和扣除 3 dB 预留后的 −2 dB 裕量，复测表为两次采集各列一行。158 kHz 缺复扫数据，162 kHz 的衰减设置不对，各补一行。
- 预扫遇到变化超预算、缺测或设置不符时返回 2，并输出 partial JSON。项目保留原扫超预算，返回 1，若只有证据不足则返回 3。复测 CSV 按项目 sweep 生成。普通校正 CSV 只反映原扫，双扫结果见 JSON、SVG 下图和 paired.csv。
- 变化过大只能作为复查线索。先排查噪底升高、信号间歇性、自动增益变化和外部前放压缩，必要时增加衰减档位并复测。两次读数一致也无法排除外部链路失真或证明符合标准。

![上图显示原扫余量，下图显示衰减复扫读数差与待复测点](../assets/attenuation.svg)

下图频率与上图对齐。绿色区间表示允许的有符号读数差，正值表示提高内部衰减后显示读数升高。红点表示变化超预算。M 表示缺少复扫点，S 表示复扫设置不符。两个字母的高度没有数值含义。

`--attenuation-csv` 按已评价的原扫频点输出。检查 `observed_repeat_att_db`、`status` 和 `fields`，缺测或设置不符时 `delta_db`、`margin_db` 留空。未获评价的原扫行另见 JSON 的 `unrated`。JSON 的 `attenuation.pairs` 保留有效配对，`attenuation.issues` 包含变化超预算和未能配对的点。密集频点可能在图上重叠，逐点查表时以 CSV 为准。

### 按衰减档位核对噪底

[Keysight《Spectrum Analysis Basics》第 71 页](https://www.keysight.com/content/dam/keysight/en/doc/gate/application-notes/5952-0292.pdf#page=71) 讨论了输入衰减对低电平信号测量的影响。提高衰减后需要重新检查本档位的噪底。使用 [配置示例](../assets/floor.json) 时，在 `attenuation_check` 中成对指定 `floor_column` 和 `min_clearance_db`。

为每档准备同频、相同接收机设置和相同参考面的噪底读数，按频点填入对应 CSV。记录噪底采集时的端接、前置放大器、检波器、RBW 和驻留时间。此列单位为输入折算 dBµV，不能直接填入 dBm/Hz、标称灵敏度或设备关机背景。工具假设这些采集条件已由操作者核实。空单元格表示缺测。

```sh
python3 ee-power-emi/scripts/prescan.py ee-power-emi/assets/floor-base.csv ee-power-emi/assets/floor.json --attenuation-repeat ee-power-emi/assets/floor-repeat.csv --attenuation-csv floor.csv --svg floor.svg
```

在两次接收机设置均有效后，分别计算原扫和复扫的输入读数减本档噪底。两者都达到示例设置的 6 dB 才比较变化量。6 dB 仅用于演示，不是通用合规标准。此计算不扣除噪声功率。

示例返回 2，四个原扫点保留，只有 150 kHz 可以比较。154 kHz 复扫和 158 kHz 原扫均只高出噪底 4 dB，162 kHz 复扫噪底缺测。SVG 标记 F，CSV 的 fields 列标明 base 或 repeat。复测计划为这些点同时安排原扫和复扫，便于调整接收机设置后重建可比的一对数据。若原扫或复扫本身缺测、设置不符，先处理采集问题再核对噪底。

### 直接读取四份独立采集文件

仪器分别导出两档信号和两档噪底时，可用 [独立文件配置](../assets/floor-files.json) 和 [复测工程](../../ee-sim-verify/assets/floor-project.json)。保留 `min_clearance_db`，移除 `floor_column`，按原扫、复扫顺序向 `--noise-floors` 传入两个 CSV。四份文件使用相同的表头映射、频率单位、读数单位和跳过行数。原扫或复扫文件中额外的噪底列此时不参与判定。

```sh
cd ee-power-emi
python3 scripts/prescan.py assets/floor-base.csv assets/floor-files.json --attenuation-repeat assets/floor-repeat.csv --noise-floors assets/noise-base.csv assets/noise-repeat.csv --attenuation-csv paired.csv
cd ..
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/floor-project.json --out floor-check
python3 ee-sim-verify/scripts/retest.py floor-check.json --out floor-retest.csv
```

对设置有效的信号对，按精确频率匹配各档噪底。检波器、RBW、内部衰减、驻留时间须与对应信号行一致。缺测不插值。查 `attenuation.floors` 可定位文件路径、缺失频点和不一致的字段。脚本检查输入文件是否重复，无法验证复制文件的实际采集来源。

示例预扫返回 2 并保留部分结果，工程返回 3。154 kHz 复扫噪底余量不足，重新采集两档信号和两档噪底。158 kHz 原扫噪底驻留时间不符，只重测 noise-base.csv 对应行。162 kHz 缺少复扫噪底，只补 noise-repeat.csv 对应行。复测表合计 6 行。若更新接收机设置，应相应更新信号和噪底记录，再运行原工程复核。

### 接收机过载与状态列

[R&S ELEKTRA 使用手册第 222 页](https://scdn.rohde-schwarz.com/ur/pws/dl_downloads/pdm/cl_manuals/user_manual/1178_3963_01/ELEKTRA_ELEMI-E_User_Manual_en_24.pdf#page=222) 建议出现过载提示时停止采集，消除过载后重新测量。先核对仪器的状态定义与警告适用范围。整次扫描的报警不能仅按一个频点处理。

[示例配置](../assets/receiver-status.json) 中，`receiver.columns.status` 指向 CSV 的 State 列，`receiver.status` 给出唯一认可的正常值 OK。列名和状态字符串均为示例。前后空白会被去除，大小写必须一致。只有明确正常的行参与评价，空白、未知值和过载标记都进入复核。若仪器没有导出该列，不指定这两个字段时沿用原有判定，不能据此推断接收机未过载。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/receiver-status.json --out state-check
python3 ee-sim-verify/scripts/retest.py state-check.json --out state-retest.csv
```

示例工程返回 3。154 kHz 的 41 dBµV 虽低于示例限值，因 RF_OVLD 被排除。158 kHz 的非数字读数 OVER 和 162 kHz 的空状态也被排除。原扫异常点见 `invalid_status_hz`，原始显示值见 `unrated[].observed.display`。状态正常时，非数字读数仍按输入错误处理。

相同规则适用于背景、衰减复扫和独立噪底文件。复测 CSV 中 `receiver_status` 表示需回到对应文件检查接收机告警。若调整了内部衰减等设置，重新核对噪底和相关配对记录。即使所有状态均正常，也要单独检查外部前放、限幅器与被测设备的工作条件。

## 按频率合成预扫不确定度

在仓库根目录运行合成样例。预期退出 2，JSON 仍包含全部七个校正读数。

```sh
python3 ee-power-emi/scripts/prescan.py ee-power-emi/assets/prescan.csv \
  ee-power-emi/assets/prescan-budget.json --reserve-db 3
```

参考 [NIST TN 1297 第 5 节](https://www.nist.gov/pml/nist-technical-note-1297/nist-tn-1297-5-combined-standard-uncertainty) 的合成标准不确定度及[第 6 节](https://www.nist.gov/pml/nist-technical-note-1297/nist-tn-1297-6-expanded-uncertainty) 的扩展不确定度定义。这里的工程预筛规则由项目选择，不能作为认证结论。

在配置的 uncertainty 中给出正覆盖因子 k 和 components 清单。每项填写唯一 id、来源 source、标准不确定度 standard_db。source 必须是 reading 或已配置的校正项，所有来源至少各列一次。standard_db 是非负的 dB 标准不确定度，可以是常数或按 Hz 递增的 [频率, 数值] 表。先核对校准证书的量、单位、覆盖因子和适用范围，再换算成标准值。不要将扩展值直接当作标准值。频点间线性插值，不外推。

默认各项独立。若有充分依据表明若干分量来自同一完全正相关误差源，可以使用相同的 group。先按幅值校正公式取符号，前放增益为负，其余为正。同组带符号相加，各组和独立分量再取平方和的平方根，得到 combined_db。乘 k 得 expanded_db。部分相关和未知相关性不能直接用完全相关组代替。示例 k = 2，不预设覆盖概率。

令 R 为限值减校正读数再减项目预留，U 为扩展不确定度。按 [R − U, R + U] 比较。下界非负为 within，上界严格为负为 over，其余为 uncertain。60 MHz 的 R 为 −6 dB，区间约 [−7.94, −4.06] dB。120 MHz 名义上刚好满足 3 dB 预留，但区间约 [−2.64, 2.64] dB，须复核。项目预留和测量不确定度分开记录，避免对同一误差重复扣减。

原有 above_limit、below_reserve、校正 CSV、SVG 和峰值簇仍按名义值计算。uncertainty 仅覆盖原扫中已完成校正的有效点，原扫缺失见 unrated。未覆盖的预算项见 uncertainty.missing，跨界频点见 uncertain_hz。出现任一情况，独立命令按 partial 退出 2。项目报告仍保留已观察到的名义超限，复测规划器在 uncertainty_issues 中列出待复核数据。未给出 uncertainty 时沿用名义判定。背景、内部衰减复扫和噪底对照需另行评估。

## 部分相关的校准分量

若校准资料给出了分量间的相关系数，可使用 [NIST TN 1297 附录 A](https://www.nist.gov/pml/nist-technical-note-1297/nist-tn-1297-appendix-law-propagation-uncertainty) 的协方差传播公式。以下合成数据用于验证符号和矩阵检查，所有系数均为示例假设。

```sh
python3 ee-power-emi/scripts/prescan.py ee-power-emi/assets/prescan.csv \
  ee-power-emi/assets/prescan-correlated.json --reserve-db 3
```

在 uncertainty.correlations 中填入 [分量 id, 另一分量 id, 相关系数]，例如 ["cable", "amplifier", 0.5]。每对只写一次。对角线默认为 1，未列出的非对角项按 0 处理。相关系数必须是 −1 至 1 的数值，整张矩阵必须为半正定。工具接受奇异半正定矩阵。若证书给出的舍入值组成了不合法的矩阵，先取得更精确的数据，不自动改动系数。不能同时指定 group。需要保留完全相关的分量时，在矩阵中明确写出相应关系。

以 xᵢ 表示校正公式中的符号乘以标准不确定度。合成方差为 Σ xᵢ² + 2 Σᵢ<ⱼ ρᵢⱼ xᵢ xⱼ。相关系数描述原始输入之间的关系，前放增益的减号由脚本计入。不要把减号再算入相关系数。cross_variance_db2 记录全部交叉项之和，可以为负。

示例 60 MHz 处，线缆与前放项为 2 × 0.5 × 0.2 × (−0.3) = −0.06 dB²，接收机与天线项为 2 × (−0.25) × 0.4 × 0.8 = −0.16 dB²。合成方差从 0.94 降到 0.72 dB²，k = 2 时扩展不确定度约 1.697 dB。120 MHz 仍跨界，命令预期退出 2。

这些系数适用于同一频点的不同输入，在本配置覆盖的频带内保持不变。各分量的标准不确定度仍可随频率变化。若系数随频率变化，请使用下节的校准表。跨频点相关性和跨工况协方差均未建模。缺少相关性证据时不能据此假定误差会抵消。

## 按频率插值相关矩阵

在仓库根目录运行以下[合成示例](../assets/prescan-correlation-table.json)。120 MHz 的预留后裕量区间仍跨界，预期退出 2。

```sh
python3 ee-power-emi/scripts/prescan.py ee-power-emi/assets/prescan.csv \
  ee-power-emi/assets/prescan-correlation-table.json --reserve-db 3
```

使用 uncertainty.correlation_table 时去掉固定 correlations 和各分量的 group。knots 按正频率 hz 严格递增。每个节点的 pairs 都要列出相同的分量对，顺序和方向可以不同。已列出的分量对若在某个频点不相关，应显式写 0。所有节点都检查半正定性，包括本轮未扫到的频点。

max_gap_hz 是允许在两个校准节点之间插值的最大频差，填 0 表示仅采用精确匹配的节点。该值只控制相关矩阵。超出范围时 missing 记录 outside_table，跨度过大时记录 gap 和两侧频率。节点自身始终可用。不同附件、增益档或校准工况的分界两侧不应直接插值。

在允许插值的区间内，工具对两张完整矩阵使用相同的线性权重 t = (f − f₀) / (f₁ − f₀)。因为任一向量 x 对应的二次型也是两个非负二次型的加权平均，插值后的矩阵仍为半正定。报告中的 correlation_table.bounds_hz 和 weight 分别记录两个节点及高频节点的权重。先在当前频率求各项标准不确定度，再按该点的相关矩阵合成。不要直接插值最终扩展不确定度。

示例中 60 MHz 位于 30 和 75 MHz 之间，高频权重为 2/3。线缆与前放相关系数为 0.4，接收机与天线为 −0.2，交叉项合计 −0.176 dB²。合成标准不确定度约 0.8741 dB。90 MHz 两对系数均为 0，120 MHz 交叉项合计 +0.24 dB²。所有系数描述同一频点不同输入之间的关系，不能据此推断相邻频点误差是否独立。

## 查看裕量区间与导出复核表

在仓库根目录执行以下命令。示例有待复核点，命令退出 2 并写入图表和明细。

```sh
python3 ee-power-emi/scripts/prescan.py ee-power-emi/assets/prescan.csv \
  ee-power-emi/assets/prescan-correlation-table.json --reserve-db 3 \
  --svg review.svg --budget-csv review.csv
```

![含测量不确定度的 EMI 裕量图](../assets/prescan-budget.svg)

上图保留名义读数和限值，右上角数字是扣除预留后的最差名义裕量。下图圆点表示扣除预留后的名义裕量，竖线表示按 k 扩展的区间。绿色表示区间下界非负，红色表示上界低于零，橙色表示跨界。问号表示有校正读数但缺少预算，叉号表示读数本身不能评价。图中不连接相邻误差棒，避免将离散校准信息当成连续覆盖。使用内部衰减复扫时，裕量图位于衰减差值图下方。

--budget-csv 每个原扫频率保留一行，单位见表头。remaining_low_db、remaining_high_db 是考虑测量不确定度后的裕量上下界。correlation_low_hz、correlation_high_hz 和 weight 用于追溯相关矩阵插值。missing_budget 行保留名义值，unrated 行不填校正值，具体原因见 issues_json。空字段不能当作零。原有 --csv 仍只输出可评价点的名义值，可同时使用两个不同文件名。

## 改板前后的逐点改善量

在仓库根目录运行[项目示例](../../ee-sim-verify/assets/emi-change-project.json)或直接比较两份合成数据。

```sh
python3 ee-power-emi/scripts/emi_change.py \
  ee-power-emi/assets/prescan.csv ee-power-emi/assets/prescan-revision.csv \
  ee-power-emi/assets/prescan-budget.json --min-reduction-db 0 --reserve-db 3 \
  --shared antenna --shared cable --shared amplifier --shared pad \
  --svg /tmp/emi-change.svg --csv /tmp/emi-change.csv
```

先核对板卡工况、线束位置、天线方向、接收机设置和校准链。默认两次采集使用同一份配置。校准值变化时用 `--after-profile` 提供第二份配置。配置含接收机字段时工具会核对逐行设置，包括驻留时间。示例文件只含频率与读数，需自行核对仪器记录。按两份数据的频率并集检查，缺测、无有效预算或设置不一致的点列在 `issues` 中，不对频谱插值。

改善量等于改板前电平减去改板后电平。仅将两次采集中完全相同、作用方向和幅值一致的误差列入 `--shared`，这些项在差值中抵消。其余项在两次采集间独立，各次内部仍按原分组或相关矩阵合成。不能拆分同组或非零相关的分量。两次采集间所有误差均独立时用 `--independent`。跨采集部分相关时按下一节指定系数。两次预算不同可分别指定，布置变化时需另行评估可比性。

使用上述独立或完全共用模型时，两次独立部分的标准不确定度分别为 u₀ 和 u₁，差值的扩展不确定度为 k × √(u₀² + u₁²)。下界达到目标即满足，上界低于目标即未满足，其余待定。目标 0 dB 要求不恶化。示例在 60 MHz 降低 7 ± 1.13 dB，但改板后能否留足 3 dB 仍待确认。90 MHz 升高 3 dB，导致命令退出 1。30 和 75 MHz 的区间跨过目标。

退出码评估逐点改善目标以及显式指定的频段峰值和最差裕量改善目标。0 表示全部满足，1 表示存在明确未满足点，2 表示输入错误，3 表示仍缺证据。默认单列改板后绝对预留，加 `--require-after-reserve` 将其一并纳入判定。两次均未测的频点需通过项目的 sweep 约束检查。

### 改板后重新校准

两次仪器校准结果不同时，先分别修正读数，再计算降幅。保留两次校准文件，核对测量距离、方向、工况、布置和仪器工作范围。setup 字段相同只能确认标签一致，无法证明实验条件相同。

```sh
python3 ee-power-emi/scripts/emi_change.py \
  ee-power-emi/assets/prescan.csv ee-power-emi/assets/prescan-revision.csv \
  ee-power-emi/assets/prescan-budget.json \
  --after-profile ee-power-emi/assets/prescan-recalibrated.json \
  --min-reduction-db 0 --reserve-db 3 --independent --csv /tmp/recal.csv
```

[第二份合成配置](../assets/prescan-recalibrated.json)中，前置放大器增益由 20 dB 变为 18 dB，标准不确定度由 0.3 dB 变为 0.5 dB。60 MHz 的读数从 50 降到 43 dBµV，修正量分别是 −3 和 −1 dB，场强由 47 降至 42 dBµV/m。校正后降幅为 5 ± 2.857 dB。30 MHz 的原始读数下降 1 dB，校正后反而上升 1 dB，区间仍跨零。90 MHz 明确恶化，示例退出 1。

两份配置的 setup、单位、限值、接收机要求和覆盖因子 k 必须一致。允许分别指定输入列、修正表、预算分量和相关表。CSV 中 before_raw、after_raw 保留原始读数，before_correction_db、after_correction_db 保留修正量。JSON 保留两份配置。项目对比会识别同名校准文件的内容变化。

示例假设两次误差独立。预算不同且存在共用误差时，用 `--cross-correlations` 明确各侧分量 ID 及相关系数。例如 `[["amplifier","amp_b",1]]` 表示仅两个放大器增益误差完全正相关，仍留下 |0.5 − 0.3| = 0.2 dB 的标准不确定度。仅当两侧预算一致且误差确实抵消时使用 `--shared`。

### 两次采集之间部分相关

有重复扫频、校准记录或独立统计分析支持时，将前例的所有 `--shared` 参数替换为 `--cross-correlations ee-power-emi/assets/emi-cross.json`。三种模型互斥。[合成示例](../assets/emi-cross.json)只演示输入格式，系数不能直接用作仪器规格。

每行是 `[改板前分量 ID, 改板后分量 ID, 相关系数]`。未列的跨采集项按零处理。交换两个不同 ID 表示另一对误差，需独立指定。系数定义在应用修正符号之前，放大器增益的负号由工具处理。列表格式表示全频段固定系数。CSV 和 JSON 都保留系数，项目对比会识别同名文件内的配置改变。

按 [NIST TN 1297 附录 A 的协方差传播公式](https://www.nist.gov/pml/nist-technical-note-1297/nist-tn-1297-appendix-law-propagation-uncertainty)，设两次各自的相关矩阵为 R₀ 和 R₁，跨采集矩阵为 C。联合矩阵的上下两行分块分别为 [R₀, C] 和 [Cᵀ, R₁]。工具在每个校准节点检查联合矩阵半正定性，允许完全相关产生的零特征值。组内完全相关的两个分量对另一侧同一分量必须给出一致系数。

设 a、b 为含校正符号的标准不确定度向量。降幅方差为 aᵀR₀a + bᵀR₁b − 2aᵀCb，开方后乘以 k 得到扩展不确定度。示例在 60 MHz 的方差为 2 × (0.16 + 0.64 × 0.2 + 0.04 × 0.25 + 0.09 × 0.5) dB²，降幅为 7 ± 1.657 dB。120 MHz 的降幅为 2 ± 2.006 dB，区间跨过零，尚不能确认不恶化。

### 跨采集相关系数随频率变化

有分频率校准依据时使用[跨采集校准表示例](../assets/emi-cross-table.json)。从仓库根目录运行下列命令。示例使用合成系数，90 MHz 的恶化使退出码为 1。

```sh
python3 ee-power-emi/scripts/emi_change.py \
  ee-power-emi/assets/prescan.csv ee-power-emi/assets/prescan-revision.csv \
  ee-power-emi/assets/prescan-budget.json --min-reduction-db 0 --reserve-db 3 \
  --cross-correlations ee-power-emi/assets/emi-cross-table.json --csv /tmp/emi-cross.csv
```

每个 knots 节点包含递增的 hz 及相同的有向分量对 pairs，某项为零时也需列出。各项按频率线性插值。例中 90 MHz 介于 60 和 120 MHz，权重为 0.5，天线相关系数从 0.8 和 0.4 插值得到 0.6。CSV 的 cross_bounds_hz、cross_weight、cross_correlations 分别记录两端频率、权重及该点实际使用的系数。JSON 还保留原始表。

两次采集内部及跨采集的校准表允许使用不同节点。分别遵守各自的 max_gap_hz，不外推。工具在共同有效范围内检查各表所有节点的并集，包括没有频谱读数的节点。在相邻有效节点间，联合矩阵是两端矩阵的凸组合。超过允许跨度或越界时，issues 中的 cross_table 标记 gap 或 outside_table。已有读数无需重采，复测清单保留校准复核项。若该频点同时缺少一侧读数，也会单列对应的补采请求。

### 查看改善量区间

[区间图](../assets/emi-change.svg)按改善量下界从小到大排列，最多展示 25 个可比点。圆点为名义降幅，横线为扩展不确定度区间，蓝色虚线为目标。Target 和 After reserve 分别检查降幅与改板后的绝对预留。图中数字经过舍入，临界点以原始判定为准。

CSV 按频率升序保留全部记录，包括未配对的点。用 status 筛选 over 或 uncertain，按 lower_db 升序排查风险。unpaired 行的 issue 列保存 JSON 详情，数值空白表示无法评价。保留原始配置和 JSON 报告以追溯预算。

### 按改板前后分别补采

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/emi-change-project.json --out /tmp/emi-change
python3 ee-sim-verify/scripts/retest.py /tmp/emi-change.json --out /tmp/emi-requests.csv
```

复测表的 stage 指向 before 或 after。单侧缺测只补该侧，计划要求且两侧均未采集的点分别列出。接收机状态或设置违反配置时只重测有异常的记录。若两次设置各自有效但互不一致，先在 change_issues 中核对原始设置，再决定重测哪一侧。预算缺失和降幅区间跨界也需人工复核。示例第二条命令退出 3，复测表只有表头，30 和 75 MHz 仍需复核。

### 检查频段峰值迁移

原峰值处电平下降时，还要检查邻近频点。运行[峰值迁移项目](../../ee-sim-verify/assets/emi-peak-project.json)，或在仓库根目录执行以下命令。

```sh
python3 ee-power-emi/scripts/emi_change.py \
  ee-power-emi/assets/prescan.csv ee-power-emi/assets/prescan-shift.csv \
  ee-power-emi/assets/prescan-budget.json --min-reduction-db -15 --reserve-db 3 \
  --shared antenna --shared cable --shared amplifier --shared pad \
  --peak-band 30e6 120e6 15e6 4 --svg /tmp/peak.svg
```

每个 `--peak-band` 依次指定起止频率、最大采样间隔（均为 Hz）和峰值最小降幅（dB）。可重复，分段和逐点要求同时生效。这里为突出峰值迁移，合成示例故意放宽逐点要求。60 MHz 降低 7 dB，但最高电平由 60 MHz 的 47 dBµV/m 变成 75 MHz 的 48.5 dBµV/m，降幅 −1.5 dB，未达到 4 dB 目标，退出 1。

按闭区间取校正后电平最大值。两端必须有配对读数，区间内不能存在未解决的缺测、设置或预算问题。证据不足时不输出峰值结论。retest.py 会补齐端点，并按各段最大间隔规划补测。重叠区取更严的间隔，已采集但缺预算的点保留人工复核。名义峰值并列时 hz 列出全部位置，nominal_shift_hz 留空。possible_hz 列出在逐点电平区间内仍可能成为最高点的频率。

设两次电平为 x 和 y，峰值降幅等于 maxᵢ minⱼ (xᵢ − yⱼ)。同频差值使用配对误差模型，异频差值使用两侧各自电平区间的最不利组合。对差值下界和上界分别应用上述最大最小运算。结果是给定区间下的筛查范围，不能据此声称全频段具有指定的联合置信水平。工具只检查已采样点，无法排除采样间窄峰，也不能由峰值位置变化断定两次峰值来自同一噪声源。实际扫频间隔需结合 RBW 和信号特性确定。

### 比较频段最差裕量

限值分段或随频率变化时，最高电平和最小裕量可能出现在不同频点。用 `--margin-band 起点Hz 终点Hz 最大间隔Hz 最小改善量dB` 检查最差裕量。可重复指定，并与 `--peak-band` 同时生效。下面的[合成项目](../../ee-sim-verify/assets/emi-margin-project.json)同时要求峰值降低和最差裕量改善至少 3 dB。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/emi-margin-project.json --out /tmp/emi-margin
python3 ee-sim-verify/scripts/retest.py /tmp/emi-margin.json --out /tmp/emi-margin-retest.csv
```

每个采样点的裕量为该点限值减校正后电平，限值重叠时取较严值。先在两次采集中分别求最小裕量，再用改板后最小值减改板前最小值。计算区间时将每个频点的裕量取负，复用频段最大值算法。同频差值中的限值抵消，跨频差值保留各自限值。最大间隔、端点、受阻频点和补测规则与峰值分析相同。

示例中改板后的最高电平出现在 45 MHz，最小裕量在 60 MHz。名义峰值下降 2.5 dB，区间跨过 3 dB 目标，项目和复测命令均退出 3。最小裕量从 −3 dB 增至 4 dB，改善量下界约 3.42 dB，达到目标。改板后最小裕量本身的下界约 2.06 dB，仍需复核能否留足 3 dB。

JSON 的 margin_bands 记录改善量 gain_db 和判定 status。before 与 after 分别保留最差裕量、区间、并列频点和可能成为最差点的候选频率。reserve_status 单独评估该段绝对预留。加 `--require-after-reserve` 时检查整个改板后扫频的预留。CSV 的 limit、before_margin_db、after_margin_db 用于逐点复算。SVG 分行显示峰值降幅和最差裕量改善量。

### 同时要求降幅和绝对裕量

`--reserve-db` 指定预留量，默认只展示其结果。要让任一改板后频点明确达不到预留时项目失败，额外指定 `--require-after-reserve`。未指定预留量时采用 0 dB。此项覆盖改板后整条扫频，包括峰值或裕量检查频段以外的读数。

在仓库根目录执行[联合检查项目](../../ee-sim-verify/assets/emi-reserve-project.json)，或直接导出复核表与图形。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/emi-reserve-project.json --out /tmp/emi-reserve
python3 ee-power-emi/scripts/emi_change.py \
  ee-power-emi/assets/prescan.csv ee-power-emi/assets/prescan-improved.csv \
  ee-power-emi/assets/prescan-budget.json --min-reduction-db 0 \
  --reserve-db 3 --require-after-reserve \
  --shared antenna --shared cable --shared amplifier --shared pad \
  --csv /tmp/emi-reserve.csv --svg /tmp/emi-reserve.svg
```

合成示例中所有频点的降幅下界都大于零。60 MHz 改板后电平等于限值，名义裕量为零。扣除 3 dB 预留后，剩余裕量区间约为 [−4.94, −1.06] dB。两条命令均退出 1，原因是明确未达到设计预留。仅凭这项结果无法认定违反法规限值。

JSON 的 after_reserve_check 按改板后的独立预算计算，worst 选择扣除预留后下界最小的点。上下界分别为名义裕量减预留再减、加扩展不确定度。下界非负为满足，上界小于零为未满足，跨界列入 uncertain_hz。缺少改板后读数或无法评价的点列入 unavailable_hz。即使缺少改板前数据或跨采集校准，仍保留可用的改板后判定。CSV 中 unpaired 行也可有 after_reserve 及上下界。

启用联合检查后，任一明确失败使退出码为 1，同时缺证据时保留 incomplete 标志。没有明确失败但仍有跨界或缺测点时退出 3。复测计划将跨界点放入 after_reserve_uncertain_hz 供人工核对，不自动重复采集。violations 统计未满足的判据数，同一频点可以触发多条判据。两次均未测的频点仍需由项目扫频计划约束。

### 改板前后分别核对关机背景

按[开关机对照方法](#对照开机谱与关机背景)为两次开机测量分别采集关机谱。保留相同端接、位置和接收机设置，记录测量时间。用 `--ambient-pair 原板关机.csv 改板关机.csv` 指定两份独立背景，再用 `--min-on-off-db` 指定开机减关机读数的最低允许差值。四份采集文件必须独立。每侧使用对应的校准配置，有接收机字段时逐点核对实际设置，包括驻留时间。

在仓库根目录运行[四份频谱项目](../../ee-sim-verify/assets/emi-background-project.json)。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/emi-background-project.json --out /tmp/emi-bg
python3 ee-sim-verify/scripts/retest.py /tmp/emi-bg.json --out /tmp/emi-bg-requests.csv
```

合成示例的 6 dB 仅是项目筛查要求。60 MHz 的改板后开机读数为 47 dBµV，关机为 45 dBµV，差值仅 2 dB。120 MHz 缺少改板后背景。项目退出 3，复测表为 60 MHz 安排改板后开机与关机各一次，为 120 MHz 只安排改板后关机一次。设置不符时先复核关机记录。通过筛查仅表示读数差达到指定值，不能证明干扰源或排除环境变化。

开关机差值默认按名义读数计算，不对数相减推算设备独立发射，也不改变开机电平、降幅或绝对裕量。与 prescan.py 针对限值的背景余量检查分开使用。JSON 的 background.affected_hz 和每段的 background_review_hz 标记受影响频点，CSV 的 before_off_delta_db、after_off_delta_db 保留两侧读数差。存在背景问题时报告 incomplete，若有明确的开机判据失败仍退出 1。应在受控环境复测后再归因。

### 检查关机背景漂移

两次开关机差值都足够时，环境仍可能变化。已有 `--ambient-pair` 和 `--min-on-off-db` 时，可加 `--max-off-drift-db` 指定两次校正后关机电平差的绝对值上限。仅在相同频率、各自开关机设置匹配、两次开机设置也一致时计算。未配置接收机字段时需人工核对原始设置。漂移量为改板后关机电平减原板关机电平，正值表示升高。两侧可分别使用校准文件。

运行[关机背景漂移项目](../../ee-sim-verify/assets/emi-drift-project.json)并查看复测清单。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/emi-drift-project.json --out /tmp/emi-drift
python3 ee-sim-verify/scripts/retest.py /tmp/emi-drift.json --out /tmp/emi-drift-requests.csv
```

合成示例的开关机差均至少为 6 dB。45 MHz 关机背景下降 3 dB，恰好达到允许边界。60 MHz 升高 6 dB，超出示例的 3 dB 上限。项目保留开机降幅，标记证据不足并退出 3。复测计划在 60 MHz 为两版各安排一次开机和关机采集，以便在稳定环境下重新比较。若同时存在开关机差不足，同一频点和采集阶段只列一次。只有一侧关机缺测时仅补缺少的记录。

JSON 的 background.drift 中，changed_hz 列出超出阈值的点，unavailable 列出无法对照的频点，worst 按绝对值选择但保留变化方向。CSV 的 before_off_level、after_off_level 使用校正后单位，off_drift_db 保存有符号差值。默认按名义值筛查，不能据此推断设备自身发射量。另有背景预算时可按下一节检查漂移区间。

### 关机背景漂移不确定度

在 `--max-off-drift-db` 基础上加 `--off-budget ee-power-emi/assets/off-budget.json`。这里的[独立预算文件](../assets/off-budget.json)描述两次校正后关机电平的合成标准不确定度和相互关系。每个节点填写频率 hz、两侧标准不确定度 before_db 与 after_db，以及两次误差的相关系数 rho。不得将已乘覆盖因子的扩展不确定度直接填入。此文件不改变开机降幅、绝对预留或开关机差的判定。

从仓库根目录运行[项目示例](../../ee-sim-verify/assets/emi-drift-budget-project.json)。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/emi-drift-budget-project.json --out /tmp/emi-drift-u
python3 ee-sim-verify/scripts/retest.py /tmp/emi-drift-u.json --out /tmp/emi-drift-u.csv
```

两次关机标准不确定度为 a、b 时，差值方差为 a² + b² − 2ρab。示例假设节点之间的协方差矩阵随频率线性变化，因此在跨度不超过 max_gap_hz 时线性插值差值方差，再开方并乘覆盖因子 k。超出节点范围或跨度过大时保留名义变化并记录 missing_budget。节点处直接采用该点预算。

设有符号漂移为 Δ，扩展不确定度为 U。漂移绝对值区间为 [max(0, |Δ| − U), |Δ| + U]。上界不超过阈值时通过，下界超过阈值时列入 changed_hz，其余列入 uncertain_hz。worst 仍按名义绝对值选择，worst_bound 按可评估的上界选择。两种最差点可能不同。

合成示例在 45 MHz 的漂移为 −3 dB，绝对值区间约为 [2.09, 3.91] dB，跨过 3 dB 阈值。60 MHz 的漂移为 +6 dB，绝对值区间为 [5, 7] dB。两条命令均退出 3。复测工具在 60 MHz 列出四条采集请求，在 45 MHz 只安排人工复核。缺少预算时先补资料。CSV 的 off_drift_expanded_db、off_drift_abs_low_db 和 off_drift_abs_high_db 可用于逐点复算。

### 按区间检查开关机电平差

已有两次开关机对照时，加 `--contrast-budgets 原板预算.json 改板后预算.json`。两侧各使用一份预算，参数相同可复用同一文件。每个校准节点的 on_db 和 off_db 是该侧开机和关机读数的标准不确定度，rho 是二者的相关系数。共用校准项应在合成预算和相关性中一致体现。预算按频率插值差值方差，沿用上一节的跨度和覆盖规则。此处检验每次开机减关机的有符号差值，另用 `--off-budget` 检验两次关机之间的绝对漂移。

在仓库根目录运行[区间检查项目](../../ee-sim-verify/assets/emi-contrast-project.json)。[示例预算](../assets/contrast-budget.json)两侧均取 k = 2，开机和关机标准不确定度均为 0.5 dB，相关系数为 0.5。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/emi-contrast-project.json --out /tmp/emi-contrast
python3 ee-sim-verify/scripts/retest.py /tmp/emi-contrast.json --out /tmp/emi-contrast-requests.csv
```

若区间下界达到最小差值则通过。上界仍低于要求时，安排该侧开关机复测。区间跨界和缺少预算分别标记 uncertain_contrast 和 missing_contrast_budget，保留名义读数并提示人工复核。示例在改板后 90 MHz 的开关机差为 6 ± 1 dB，无法确认达到 6 dB 要求。两条命令均退出 3，复测文件只有表头，待复核点在第二条命令的 JSON 输出中。

JSON 的 background.stages 中按 before_off、after_off 分列。worst 是名义差最小点，worst_bound 是已评估下界最小点。CSV 的 before_off_low_db、before_off_high_db 和对应的 after_off 列保留上下界。开关机差、背景漂移和改板降幅分别评估，未据此计算联合置信概率。
