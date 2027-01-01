# 改变开关频率后追踪 EMI 峰

当 500 kHz 的 Buck 与 1 MHz 的时钟都可能解释 3 MHz 附近的峰时，单张频谱无法区分两个来源。先按 [Tektronix EMI 排查应用笔记](https://download.tek.com/document/EMI-Troubleshooting_App-Note_48W-67730-0.pdf) 的思路检查板上热点和耦合路径，再用不同工况核对频率变化。

## 采集数据

1. 在器件允许的工作范围内选择设置。记录板号、负载、线束、探头位置、工作模式、检波器、RBW、频率步进和观察时间，保持布置一致。关机扫一次背景。
2. 先采基线 A，再只改变 Buck 频率采 B，最后保持 Buck 设置并只改变时钟采 C。每次记录实际测到的各个基频，保留未改变的来源。
3. 为准备比较的峰分配跟踪编号。用局部加密扫描或同步近场记录核实跨工况对应关系。峰分裂或重叠时可列多种跟踪假设，不能把同一次未分辨的读数计为两个独立峰。无法对应时缺省该条观测，保留待复测状态。
4. 按仪器频率准确度、峰定位重复性、漂移和频率网格确定绝对误差上界。RBW 和幅值不确定度不能直接填作该值。缺少上界时先补测。

## 运行合成案例

在 ee-power-emi 目录执行以下命令。

```sh
python3 scripts/harmonics.py assets/harmonics.csv --max-order 20
```

CSV 表头为 `kind,id,state,hz,error_hz`。kind 为 source（基频）或 peak（待查峰）。每个 id 在每个 state 最多一条记录。所有基频必须覆盖全部工况。hz 为中心频率，error_hz 为对称绝对误差上界，两者单位都是 Hz。命令行指定搜索的最高整数阶次，含基波，范围为 1 至 10000。

| 轨迹 | 示例结果 | 后续动作 |
|---|---|---|
| P1 | 与 Buck 六次谐波相容，B 工况中心值残差 −200 Hz | 在开关回路附近复测 |
| P2 | 与时钟三次谐波相容 | 对比时钟走线和线束上的近场峰 |
| P3 | 固定频率交集为 7,248,800 至 7,251,000 Hz | 复查关机背景及未改变的振荡源 |
| P4 | 时钟基波和固定频率都能解释 | 缩小测量误差或扩大允许的调频间隔 |
| P5 | 所列模型均无法解释 | 复核配对、遗漏的频率源与调制情况 |

P1 和 P2 在 A 工况相近，示例展示两条跟踪假设。实际测量中应保留原始频谱和分辨依据。

## 读报告

对于某工况，实际基频在 [a,b] 内，峰在 [L,H] 内。要求整数阶次 n 满足 L/b ≤ n ≤ H/a。脚本按输入十进制精确求交，要求同一来源在所有已测工况使用同一阶次。每条候选的 evidence 列出预测区间、与峰的交集、反推的基频区间和中心频率残差。excluded_order_bounds 的下界大于上界表示不存在共同阶次。另将所有峰区间求交，检查固定频率解释。

harmonic_candidate 只表示所列模型中有一个谐波候选。fixed_possible 表示只有固定频率相容。ambiguous 保留多种解释。unexplained 只排除了已列出的模型和阶次。缺测轨迹标为 incomplete，候选仅供复测。未指定联合检查时，退出码 0 表示轨迹完整，1 表示有缺测，2 表示输入错误。均不表示满足发射限值。

默认逐条筛查。工具不自动配对原始频谱，可按下文另查双频互调，未拟合调制边带。[TI SLYT809](https://www.ti.com/lit/an/slyt809/slyt809.pdf) 展示了展频对谐波峰形的影响。对展频、跳脉冲或宽带噪声，先检查时频变化和实际开关模式。最终仍须结合背景、耦合路径、受扰端响应和[校正后的预扫](prescan.md)复测。

## 多条谱线能否共用基频

同一工况内，来自同一个稳定时钟的整数谐波必须能反推出相同的基频。只选择同期观测、可独立分辨的谱线。不要把同一未分辨峰的两种跟踪假设一起提交。若扫频期间工作点变化，先按稳定时段拆分记录。

在 ee-power-emi 目录运行合成案例。第一条命令退出码为 0，第二条预期为 1。

```sh
python3 scripts/harmonics.py assets/harmonics-joint.csv --max-order 10 --joint P2 P3
python3 scripts/harmonics.py assets/harmonics-joint.csv --max-order 10 --joint P2 P3 P5
```

| 假设 | A 工况反推的 Buck 基频（Hz） | B 工况反推的 Buck 基频（Hz） |
|---|---:|---:|
| P2 为二次谐波 | 499600 至 499800 | 520100 至 520300 |
| P3 为三次谐波 | 499700 至 499900 | 520100 至 520300 |
| P5 为五次谐波 | 500200 至 500400 | 520100 至 520300 |

P2 和 P3 在 A 工况共享 499700 至 499800 Hz。加入 P5 后，所需下限比共享上限高 400 Hz。先复核 A 工况的基频漂移、峰编号及同步性。400 Hz 是基频区间之间的距离，五次谐波处对应 2000 Hz。单凭这个矛盾无法判断哪一条峰归属有误。

--joint 对每条所选轨迹选择一个来源与整数阶次，所有工况沿用该选择。不同轨迹可以来自不同来源，同一来源的同一阶次只能使用一次。每个来源在每个工况单独求交，允许不同工况有不同基频。固定频率解释仍保存在逐条报告里，联合检查只测试整数谐波假设。

- unique 和 ambiguous 分别表示有一组和多组可行分配。supported 列出每条轨迹在完整可行分配中出现过的候选，不能随意拼接不同分配。examples 最多展示八组，shared_hz 是该组的基频交集。唯一分配仍需实测确认。
- inconsistent 表示不存在可行分配。检查 without_candidates 及 conflicts 中的区间分离或谱线复用记录。conflicts 最多保留八个被排除的分支，即使另有可行解也会显示。
- incomplete 表示所选轨迹缺测。search_limit 表示已尝试 50000 次候选分配仍未搜完，此时 fits_found 只是下界。缩小有证据支持的阶次范围或分组复测，不能据此断言无解或唯一。
- 有任一轨迹缺测、联合检查无解或搜索未完成时退出码为 1。输入错误为 2。其余为 0，包括存在多种可行分配的情况。

## 检查两路频率的和频与差频

若两路开关时钟同时工作时出现新的窄带峰，可按 [ADI 的双音失真说明](https://www.analog.com/en/resources/analog-dialogue/articles/confused-about-amplifier-distortion-specs.html) 检查可能的非线性混频。先确认测量链没有过载，在相同布置下分别改变两路频率。若设备允许，记录只启用其中一路时该峰是否仍然存在。

在 ee-power-emi 目录运行合成示例。

```sh
python3 scripts/harmonics.py assets/harmonics-mix.csv --max-order 10 --mix-order 3
```

| 工况 | Buck（kHz） | 时钟（kHz） | 和频（kHz） | 差频绝对值（kHz） | 两倍 Buck 减时钟（kHz） | IM3 峰（kHz） |
|---|---:|---:|---:|---:|---:|---:|
| A | 500 | 1020 | 1520 | 520 | −20 | 20 |
| B | 520 | 1020 | 1540 | 500 | +20 | 20 |
| C | 520 | 1010 | 1530 | 490 | +30 | 30 |

只比较 A、B，IM3 峰看起来没有移动。第三个工况 C 改变时钟后，峰移到 30 kHz。报告保留 signed_hz 以便检查差频方向翻转。

--mix-order 指定双频组合的最高总阶次，范围 2 至 32，与单源 --max-order 分开。脚本对每对来源检查 |m·f₁ + n·f₂|，其中 m 为正整数，n 为非零整数，阶次为 m + |n|。同时反转两项符号产生相同频率，只记录一次。所有工况共用同一对系数。基频的独立区间按系数传播，符号翻转时交换上下界。若有符号区间跨零，绝对频率下界为零。branches 列出与观测相容的正负分支，residual_hz 为峰中心减去基频中心组合的绝对值。

mix_candidates 列出双频候选。仅有一个双频解释时状态为 mix_candidate，存在固定频率、单源谐波或其他组合等竞争解释时为 ambiguous。缺测时仍标记 incomplete。和 --joint 同用时，联合检查只考虑单源谐波，报告中标记为 harmonics_only。该联合检查无解不能排除混频。

本工具只检查频率关系，无法从频率推出干扰幅度或非线性器件位置。同步或锁相来源的误差可能相关，独立区间会保留过多候选。请核实两路信号是否同时存在，并通过改变输入电平、接收机衰减或近场测点检查混频是否来自测量链。

## 联合核对谐波与互调峰

当一组峰中同时出现和频、差频或单源谐波时，逐条匹配可能给出互相冲突的时钟值。对同时存在、能独立分辨的谱线使用以下命令。

```sh
python3 scripts/harmonics.py assets/harmonics-mix.csv --max-order 10 --mix-order 3 --joint-mix Sum Beat IM3
```

示例中三条峰可用同一对基频解释。查看 joint.examples 中的 lines 和 witness。工况 A 的一组可行值为 500 kHz 和 1020 kHz，三个有符号组合频率分别为 1520、−520、−20 kHz。工况 B 改为 520 kHz 和 1020 kHz，第三个组合频率翻至 +20 kHz。仪器显示值应与组合频率的绝对值比较。

--joint-mix 需要 --mix-order，与仅检查单源谐波的 --joint 互斥。联合求解按以下规则工作。

1. 每条轨迹选择一个单源谐波或双源组合。所有工况沿用相同系数，不同轨迹不可重复占用同一组系数。每个工况内，同一来源只允许一个基频值。
2. 若峰在 [L,H]，带符号组合须落在 [L,H] 或 [−H,−L]。逐工况检查可用分支，把所有谱线和基频的约束放在一起，用有理数消元，再反代出一组可行基频。各工况可以采用不同的正负分支。
3. fits_found 统计可行的系数分配数。同一分配即使有多个符号分支或多个基频解，也只计一次。unique 只说明系数分配唯一。witness 展示一个可行点，输出数字经过浮点舍入，不表示真实测量值或完整误差范围。
4. 无解时先查 without_candidates，再看 conflicts 中的冲突工况及系数。冲突只针对对应分支。搜索计入候选分配、符号尝试和消元时的上下界配对，达到 500000 的计算预算且仍需继续时返回 search_limit，退出码为 1。此时可缩小已知阶次范围复算。

固定频率假设不参与联合分配。每条互调线只含两个来源，允许多条线共用三个或更多来源。该检查不估算混频幅度，也不能证明具体的非线性位置。

## 为缺测轨迹安排复扫

若已经记录工况 C 的基频，但还未定位 C 的噪声峰，可先用 A、B 的读数预测要扫的区间。以下合成案例从 harmonics-mix.csv 中移除了 C 的三条峰。输出文件需使用新路径。命令保留缺测状态，预期退出码为 1。

```sh
python3 scripts/harmonics.py assets/harmonics-retest.csv --max-order 10 --mix-order 3 \\
  --retest-padding-hz 1000 --retest-csv windows.csv
```

| 待查轨迹 | 工况 C 的候选 | 复扫区间（kHz） |
|---|---|---:|
| IM3 | 固定频率 | 18.5 至 21.5 |
| IM3 | 三阶差频 | 28.5 至 31.5 |
| Beat | 差频 | 488.7 至 491.3 |
| Sum | 和频 | 1528.7 至 1531.3 |

A、B 工况的 IM3 都在 20 kHz 附近。若只复测原峰，可能漏掉 C 工况的 30 kHz 互调峰。复扫时保留两个区间的原始记录。将实际观测补回输入后重跑，参照完整样例 assets/harmonics-mix.csv 核对候选变化。未检出时保留缺测及噪底记录，不要把预测值写成实测值。

--retest-padding-hz 指定预测区间两侧各扩展多少 Hz。根据下一次扫描的频率定位误差和预期漂移填写，示例的 1000 Hz 仅供演示。固定频率取已测区间交集，谐波和互调按缺测工况的基频范围计算。下界截到零，实际扫频前还需核对仪器频率覆盖、步进、RBW 和驻留时间。零宽区间表示定点核对。

工具把同一工况内相接或重叠的区间合并，targets_json 保留每条轨迹的原始预测和系数。没有候选的轨迹列为 no_candidate，频率栏留空，应回到宽带搜索并核对配对。计划使用逐条候选，不依赖联合求解，也不自动控制仪器。省略 --retest-csv 时仍可查看 JSON 中的 retest。

## 从复扫频谱回填候选峰

用相同的工况编号、候选阶次和扩展宽度重建复扫计划。以下示例的人工门限、频率误差和扫频步进仅用于合成数据。执行时请使用新的草稿文件名。

```sh
python3 scripts/harmonic_readback.py assets/harmonics-retest.csv assets/harmonics-sweep.csv \
  --max-order 10 --mix-order 3 --retest-padding-hz 1000 \
  --max-step-hz 250 --threshold-dbuv 35 --error-hz 500 --draft draft.csv
python3 scripts/harmonics.py draft.csv --max-order 10 --mix-order 3 \
  --joint-mix Sum Beat IM3 --retest-padding-hz 1000
```

频谱 CSV 表头为 state,hz,level_dbuv。同一工况的频率必须严格递增，按实际测量面统一校正为 dBµV。可在不同复扫窗口之间跳频。先核对检波器、驻留时间、RBW、背景及仪器噪底，再设置最大允许步进、峰值门限和峰频绝对误差。门限用于找峰，不是合规限值。扩展宽度应覆盖测频误差和预期漂移，窗口边缘外也应各留一个邻点。

脚本检查窗口两端和区间内的采样间隔，保留达到门限、严格高于左右邻点的局部峰。观测误差区间必须与未扩展的预测区间相交。示例中 20 kHz 附近没有达到门限的峰，另一个候选窗口出现 30 kHz 峰。三个回填频率为 30 kHz、490 kHz 和 1.53 MHz。

| 标记 | 处理 |
|---|---|
| missing_span、coarse_step、no_samples | 补齐覆盖或加密扫描 |
| unbracketed、flat_peak | 增加边缘采样或细扫平顶区 |
| no_peak、no_candidate | 核对噪底、目标轨迹及频率假设 |
| multiple_peaks、shared_peak | 检查多个竞争峰或不同轨迹共用峰的情况 |
| invalid_lower_bound | 检查测频误差是否大于或等于峰频 |

任一相关窗口未覆盖时，即使其他窗口找到峰也保留复核状态。同一合并窗口的采样问题会影响该窗口内的所有目标。--draft 仅把无上述问题的唯一匹配追加到原表副本。复核时检查原始波形、背景和联合拟合结果。草稿不覆盖原文件，也不会把未检出记为零。退出码 0 表示没有待复核项，1 表示仍有待复核项，2 表示输入或输出错误。

## 用关机背景核对复扫峰

在相同布置下关闭被测设备，保留工况标签，重复扫频。两份 CSV 使用相同测量面和单位。先人工核对线束、接收机设置、校准和采集时间。背景只用于排查重叠，不能通过两个 dBµV 读数相减求出被测设备单独的发射电平。参见[预扫的测量布置](prescan.md#先确定比较对象)。

```sh
python3 scripts/harmonic_readback.py assets/harmonics-retest.csv assets/harmonics-sweep.csv \
  --max-order 10 --mix-order 3 --retest-padding-hz 1000 \
  --max-step-hz 250 --threshold-dbuv 35 --error-hz 500 \
  --background assets/harmonics-off.csv --background-radius-hz 500 \
  --min-contrast-db 6 --draft background-draft.csv
```

这个合成案例预期退出码为 1。开机时 IM3 的峰在 30 kHz，幅值为 48 dBµV。关机后同一频点只有 20 dBµV，但 30.25 kHz 有一个 45 dBµV 的峰。检查 ±500 Hz 后，差值只有 3 dB，比示例要求低 3 dB。因此草稿只补入 Beat 和 Sum，IM3 留待复核。示例中的 6 dB 由使用者设定，不是通用合规判据。

启用 --background 时必须同时指定搜索半径和最小正差值。按两次测频误差、重复性和可能漂移选半径。半径为零时只接受完全相同的频点。对每个开机峰，工具按相同工况选取覆盖搜索带的背景样点，包含紧邻两端的包围点，取最高读数。若两次频率网格错开，这种处理可能偏保守。查看 band_hz、sampled_hz 和 worst_hz 核对实际使用范围。

- background_missing 表示缺少该工况或未覆盖完整搜索带。
- background_gap 表示背景采样间隔超过 --max-step-hz。
- background_no_sample 表示搜索带内无实测点，不能只靠带外读数判断。
- background_overlap 表示开机读数减去最高背景读数小于要求。恰好等于要求时允许通过这项检查。

任一相关候选出现上述问题时，该轨迹不写入草稿。若未提供关机背景，报告中的 background 为 null，仍需另行排除环境干扰。单次背景记录无法反映间歇性外部信号或长期漂移。

## 对比开机测试前后的背景漂移

按关机、开机、再次关机的顺序记录三份频谱。保持供电布置、接收机、线束和探头位置一致。用 --background 指定第一次关机记录，--background-after 指定第二次关机记录。两份背景在每个候选峰的搜索带及两端包围点上应使用相同频率网格。程序检查文件是否相同，采集时间和工况仍须核对原始记录。

```sh
python3 scripts/harmonic_readback.py assets/harmonics-retest.csv assets/harmonics-sweep.csv \
  --max-order 10 --mix-order 3 --retest-padding-hz 1000 \
  --max-step-hz 250 --threshold-dbuv 35 --error-hz 500 \
  --background assets/harmonics-before.csv --background-after assets/harmonics-after.csv \
  --background-radius-hz 500 --min-contrast-db 6 --max-background-drift-db 3 \
  --draft paired-draft.csv
```

示例使用合成数据，预期退出码为 1。开机峰必须分别满足两次背景对比度要求。工具还会逐点计算后一次背景减前一次背景的读数差。drift 报告绝对变化最大的频点，并保留变化方向。最大绝对变化超过 --max-background-drift-db 时标为 background_drift，等于门限时通过这项检查。示例门限按演示需要选取，实际门限请结合重复测量的波动和项目预算设置。

| 开机候选 | 两次背景对比度 | 最大逐点变化 | 草稿处理 |
|---|---|---|---|
| IM3，30 kHz | 3 dB、28 dB | −25 dB | 对比度不足且背景漂移，复核 |
| Beat，490 kHz | 16 dB、16 dB | +12 dB | 背景漂移，复核 |
| Sum，1.53 MHz | 28 dB、28 dB | 0 dB | 追加到草稿 |

在 Beat 的搜索带内，背景峰从 490.25 kHz 移到 489.75 kHz。虽然两次最高读数都是 32 dBµV，peak_change_db 为零，但两个频点各变化 12 dB。绝对变化并列时报告较低频点。

查看 windows 中对应峰的 background_pair.before 和 after 可区分哪次背景存在问题。任一侧未覆盖、步进过大或带内缺测时，不给出漂移值。两侧各自覆盖但网格不同则标记 background_grid_mismatch，请按同一网格复扫。两次关机记录无法排除仅在开机测试期间发生的外部干扰。

## 读数接近背景门限时

若有每次测量的幅值绝对误差上界，可用 --level-bounds-db 按开机、第一次关机、第二次关机的顺序输入非负 dB 值。只有一次关机记录时填前两个值。每个上界适用于该份记录的全部相关频点。不要直接填入标准差或未经换算的置信区间。省略参数时沿用标称值判断。

```sh
python3 scripts/harmonic_readback.py assets/harmonics-retest.csv assets/harmonics-sweep.csv \
  --max-order 10 --mix-order 3 --retest-padding-hz 1000 \
  --max-step-hz 250 --threshold-dbuv 35 --error-hz 500 \
  --background assets/harmonics-before.csv --background-after assets/harmonics-after.csv \
  --background-radius-hz 500 --min-contrast-db 15 --max-background-drift-db 13 \
  --level-bounds-db 1 1 0.5 --draft bounded-draft.csv
```

本例调整了演示门限以检查临界值，预期退出码为 1。490 kHz 的标称对比度为 16 dB，标称最大绝对漂移为 12 dB。按读数，两项都留有 1 dB 裕量。计入测量误差后，情况如下。

| 检查 | 允许条件 | 可能范围 | 最差裕量 |
|---|---|---|---:|
| 开机减第一次关机 | 至少 15 dB | 14 至 18 dB | −1 dB |
| 开机减第二次关机 | 至少 15 dB | 14.5 至 17.5 dB | −0.5 dB |
| 两次关机最大绝对漂移 | 至多 13 dB | 10.5 至 13.5 dB | −0.5 dB |

对比度上下界由标称差值加减相关两份记录的误差上界之和得到。最大绝对漂移只使用两份关机记录的上界，下限截到零。此法允许误差沿相反方向变化，未抵消共用校准项。若误差相关，区间可能偏宽。

报告中的 margin_db 是标称裕量，minimum_margin_db 是最差裕量。区间同时包含通过值和不通过值时标记 background_contrast_uncertain 或 background_drift_uncertain，暂停回填该轨迹。整个区间都不通过时保留 background_overlap 或 background_drift。最差裕量恰好为零时通过对应检查。

开机记录的幅值误差上界也用于检查局部峰位和门限。若误差足以改变判断，应加密复扫并核对测频误差。

## 检查弱峰和峰位

只提供开机记录时，--level-bounds-db 接受一个幅值绝对误差上界。提供一次或两次关机记录时，按上节追加相应上界。以下合成案例将开机记录各频点的读数误差限定为 ±1 dB，预期退出码为 1。

```sh
python3 scripts/harmonic_readback.py assets/harmonics-retest.csv assets/harmonics-marginal.csv \
  --max-order 10 --mix-order 3 --retest-padding-hz 1000 \
  --max-step-hz 250 --threshold-dbuv 35 --error-hz 500 \
  --level-bounds-db 1 --draft marginal-draft.csv
```

- IM3 的一个候选在 30 kHz。另一个候选窗口内，20 kHz 读数为 34 dBµV，上界恰好达到 35 dBµV 的找峰门限。工具保留这个竞争解释，标为 peak_threshold_uncertain。
- Beat 在 490 kHz 读到 48 dBµV，右侧样点为 46 dBµV。考虑误差后两者可能同为 47 dBµV，无法保证峰位，标为 peak_position_uncertain。
- Sum 在 1.53 MHz 的峰即使取下界也达到门限，并严格高于相邻点的上界。草稿只追加这一条。

windows 中的 peaks 保留标称峰。possible_peaks 还包括在误差范围内可能达到门限、可能严格高于左右邻点的样点。minimum_gap_db 为中心样点下界减去较高邻点上界，等于零时仍需复核。候选样点只有在测频误差范围与目标预测区间相交时才影响该轨迹。缺失相邻点时标记 unbracketed。

计算允许相邻点的误差向相反方向变化，对共同增益误差可能偏保守。检查范围限于实际采样点，无法排除样点之间的窄峰。未提供关机记录时仍需另查环境干扰。

## 区分共同增益和逐点误差

只有校准记录或重复测量能支持误差分解时才启用此模型。若只知道总上界，仍将总值填入 --level-bounds-db，保留原有保守判断。下列三项按绝对上界相加，避免把同一项重复计入。

| 参数 | 误差在模型中如何变化 | 影响哪些检查 |
|---|---|---|
| --level-bounds-db | 拆分后剩余的逐点误差，不同频点可以反向变化 | 门限、峰位、对比度、漂移 |
| --sweep-gain-db | 每条扫描各有一个常量，在该记录的所有频点相同 | 门限、对比度、漂移 |
| --shared-gain-db | 所有扫描、所有频点共用同一个常量 | 绝对门限 |

前两项按开机、第一次关机、第二次关机顺序提供，每份记录一个值。最后一项是单个非负值。启用增益项时必须明确填写逐点上界，未指定的增益项按零计算。频变校准误差不能直接作为跨频点共同增益。

```sh
python3 scripts/harmonic_readback.py assets/harmonics-retest.csv assets/harmonics-marginal.csv \
  --max-order 10 --mix-order 3 --retest-padding-hz 1000 \
  --max-step-hz 250 --threshold-dbuv 35 --error-hz 500 \
  --level-bounds-db 0.25 --sweep-gain-db 0.5 --shared-gain-db 0.25 \
  --draft gain-draft.csv
```

合成案例的开机总上界仍为 1 dB。490 kHz 峰和右侧样点相差 2 dB，最差差值为 2 − 2 × 0.25 = 1.5 dB，因此 Beat 可以追加。20 kHz 弱峰的绝对上界仍为 35 dBµV，IM3 仍需复核，命令预期退出码为 1。gain_budget 记录各项输入，on_level_bound_db 记录开机总上界。

比较两次关机记录时，设逐点误差上界之和为 P，两条记录各自增益上界之和为 G。共同增益抵消。若标称逐点变化的最小值和最大值为 L、H，令 D 为两者绝对值中的较大者。最大绝对漂移的上界为 D + G + P，下界为 max(0, (H − L)/2 − P, D − G − P)。例如两个频点分别变化 −12 和 +12 dB，整条记录的增益偏移不能同时缩小这两处变化。仅有增益误差时，下界仍为 12 dB。

## 按频率修正复扫读数

若输入 CSV 的 level_dbuv 是接收机原始电压读数，使用 --corrections 把每条记录校正到同一个电压测量面。已经校正的记录不要重复修正。该选项不适用于输出单位为 dBµV/m 的场强换算。校正方向参见[测量链修正](prescan.md#校正幅值)。

```sh
python3 scripts/harmonic_readback.py assets/harmonics-retest.csv assets/harmonics-marginal.csv \
  --max-order 10 --mix-order 3 --retest-padding-hz 1000 \
  --max-step-hz 250 --threshold-dbuv 35 --error-hz 500 \
  --background assets/harmonics-before.csv --background-after assets/harmonics-after.csv \
  --background-radius-hz 500 --min-contrast-db 6 --max-background-drift-db 15 \
  --corrections assets/harmonics-corrections.csv --draft corrected-draft.csv
```

校准文件表头为 trace,hz,correction_db。on、before、after 分别代表开机、第一次关机、第二次关机。只列出实际提交的记录，每条记录必须有自己的曲线。读数加上带符号的净修正量，线损为正，前放增益为负。每条曲线按 Hz 严格递增，在频率轴上线性插值，覆盖该记录所有工况的全部采样点。超出范围、重复节点或缺少曲线时退出 2，不写草稿。不同工况使用不同校准时，可按下一节增加 state 列。

示例故意使用变化较大的合成修正量。490 kHz 处原始读数 48 dBµV，修正量为零。490.25 kHz 处读数 46 dBµV，在 490 kHz 的 0 dB 和 490.5 kHz 的 +6 dB 之间插值得到 +3 dB。后者校正为 49 dBµV，成为新峰。若只对原峰加修正量就会错过这次峰位变化。

两次关机的局部最高读数分别校正为 31 和 33 dBµV，对比度分别为 18 和 16 dB。20 kHz 处的候选也因修正达到找峰门限，IM3 有多个竞争峰，预期退出码为 1。查看开机峰的 raw_dbuv 与 correction_db、背景的 worst_sample 以及漂移点的 before_sample 和 after_sample 可逐项复核。修正曲线只改变标称读数，剩余校准误差仍需单独提供。

## 为不同工况指定校准曲线

换过线缆、衰减器或测量路径时，先核对测量面和工况是否仍可比较。若净修正量因工况不同，使用四列表头 trace,state,hz,correction_db。每个实际出现的记录与工况组合都要有一条曲线。不同组合的节点行可以交错，同一组合内按频率严格递增。不要在一个文件中混用三列和四列格式。程序拒绝缺失、额外或范围不足的曲线，不借用另一工况的修正量。

```sh
python3 scripts/harmonic_readback.py assets/harmonics-states.csv assets/harmonics-states-sweep.csv \
  --max-order 4 --retest-padding-hz 300 --max-step-hz 200 \
  --threshold-dbuv 35 --error-hz 100 --corrections assets/harmonics-states-cal.csv \
  --draft states-draft.csv
```

合成示例用工况 A、B 确定二次谐波候选，C、D 的 Buck 基频都是 510 kHz。两次复扫在 1.02 MHz 的原始读数均为 34 dBµV。C 的修正量为 +2 dB，校正后比门限高 1 dB。D 的修正量为 −2 dB，校正后比门限低 3 dB。草稿只补入 C，D 仍需复核，预期退出码为 1。

报告的 correction_trace 和 correction_state 标明使用的曲线，三列共用格式的 correction_state 为 null。correction_nodes_hz 给出插值节点，恰好命中节点时两个值相同。对已覆盖且有采样点的窗口，可查看 highest_sample 和 threshold_margin_db。最高样点可能在窗口边缘或位于平顶，不能直接当作已确认的局部峰。

## 核对复扫接收机设置

复扫仪器若能导出逐点设置与状态，用 --receiver 载入本次实验的预期设置。先核对测试计划和仪器手册，明确检波器、RBW、滤波器带宽定义、驻留时间和测量面。以下参数为合成示例，不代表任何标准的限值或测量方法。

```sh
python3 scripts/harmonic_readback.py assets/harmonics-retest.csv assets/harmonics-receiver.csv \
  --max-order 10 --mix-order 3 --retest-padding-hz 1000 --max-step-hz 250 \
  --threshold-dbuv 35 --error-hz 500 --receiver assets/harmonics-receiver.json \
  --draft receiver-draft.csv
```

启用时，开机和所有关机频谱均须使用表头 `state,hz,level_dbuv,detector,rbw_hz,filter,dwell_ms,plane,status`。不同工况共用同一份预期设置。detector、filter、plane、status 按去除首尾空格后的文本严格比较。rbw_hz 按数值相等核对，dwell_ms 不得低于 min_dwell_ms。缺失或非法的设置值进入复核。不能从频谱反推出的设置请保留空白，避免照抄预期值。未启用该选项时沿用三列频谱格式，需人工检查设置。

- 开机数据检查整个候选窗口、两端包围点和找峰使用的紧邻点。异常会将该窗口相关轨迹标记为 receiver_on。即使该窗口没有峰，也不能据此排除其他候选。
- 关机数据检查各开机候选峰的背景搜索带及两端包围点。异常分别标记为 receiver_before、receiver_after。搜索带外的其他背景采样点不会阻止该峰回填。
- receiver.checked 和 mismatch_rows 统计各份文件的总检查行数及所有不匹配行数。窗口和峰上的 receiver_mismatches 记录相关文件角色、工况、行号、频率、不符字段和原始设置。报告中的幅值仍可供排查，受影响轨迹不写入草稿。

合成示例中，20 kHz 的驻留时间为 5 ms，低于要求的 10 ms。490.25 kHz 记录了 6dB 滤波器和 OVERLOAD 状态，预期为 3dB 和 OK。只有 Sum 写入草稿，预期退出码为 1。即使记录标签一致，仍须另查实际布置、测量链与校准有效性。

## 按频段核对接收机设置

当测试计划在不同频段规定了不同的 RBW、滤波器或驻留时间时，使用 assets/harmonics-bands.json 这样的分段配置。每段包含 start_hz、stop_hz 和一份完整的 settings。按频率升序排列，包含起点、不含终点，允许留空但不得重叠。原来的单组设置仍可直接使用。

```sh
python3 scripts/harmonic_readback.py assets/harmonics-retest.csv assets/harmonics-bands.csv \
  --max-order 10 --mix-order 3 --retest-padding-hz 1000 --max-step-hz 250 \
  --threshold-dbuv 35 --error-hz 500 --receiver assets/harmonics-bands.json \
  --draft band-draft.csv
```

合成案例在 100 kHz 切换接收机设置。低频段采用 300 Hz、3dB 滤波器和至少 10 ms 驻留，高频段采用 1000 Hz、6dB 滤波器和至少 20 ms 驻留。两个频段各有 26 个采样点，490.25 kHz 误用了低频段设置，影响 490 kHz 的峰位判断。草稿保留 IM3 和 Sum，Beat 待复测，预期退出码为 1。示例数值仅用于测试。

receiver.expected.bands 中的 checked 分别列出每段内各份记录的样点数。receiver_mismatches 中的 band 从零开始编号。outside_bands 表示采样点或所需区间未被设置表覆盖。band_transition 表示同一检查窗口及其所用邻点跨越频段边界，哪怕各行都符合各自设置也会触发复核。这类窗口问题不计入 mismatch_rows。建议按测试计划分段复扫，在边界附近分别保留同一设置的相邻点，避免把接收机切换导致的幅值跳变当作谱峰。
