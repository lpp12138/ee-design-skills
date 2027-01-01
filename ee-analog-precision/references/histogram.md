# 用码密度检查 ADC 静态线性度

先确认数据手册的直线拟合方式、码序、采样率、输入幅度和温度。[ADI 的 INL/DNL 定义与图 1](https://www.analog.com/en/resources/technical-articles/inldnl-measurements-for-types-of-highspeed-adcs.html) 解释了参考直线如何影响结果。本方法用首末内部转换点连线，给出转换点 INL。与最佳直线拟合、按码中心计算的指标比较前，先统一定义。

## 采集斜坡或正弦数据

1. 保持基准、电源、采样时间和前端增益稳定。记录输入在 ADC 引脚处的实际幅度、偏置、频率及驱动器带宽。使输入跨越首末内部转换点，并遵守器件输入范围。确认两端码都有命中，另用示波器排除源或放大器削顶。
2. **匀速斜坡**要求单位电压内的停留时间恒定。单向锯齿应去掉回扫和停顿，三角波可分开比较上行和下行。斜率随电压变化会形成假 DNL。**正弦波**要求低失真且相位采样均匀。两端天然比中间密集，不能把各码计数直接除以全局平均数。参照 [ADI《Data Conversion Handbook》第 5 章](https://www.analog.com/media/en/training-seminars/design-handbooks/Data-Conversion-Handbook/Chapter5.pdf#page=42) 规划激励和采样。
3. 避免采样反复落在少数相位。相干采集时选互质的记录周期数与样本数，并确认不同相位数足够。保留原始码流，按模拟输入递增顺序排列码值。二补码先按有符号数解码，再平移到从零开始的码序。不要把未上报的计数自动视为零。

## 从累计计数推得转换点

设 N 位 ADC 有 M = 2ᴺ 个码，H[i] 为码 i 的命中数，L 为总命中数。对 k = 1 … M−1，转换点 k 表示从码 k−1 进入码 k。假设转换顺序单调且噪声可忽略，输入低于该转换点的概率约为 `p[k] = sum(H[0:k]) / L`，其中求和不含 H[k]。

根据 [ADI 码密度测试的正弦幅度分布](https://www.analog.com/en/resources/technical-articles/histogram-testing-determines-dnl-and-inl-errors.html)，将累计概率代入对应分布的反函数，可得归一化转换点 T[k]。匀速斜坡取 `T[k] = p[k]`，均匀相位正弦取 `T[k] = −cos(π p[k])`。未知的恒定偏置与正比例幅度在端点归一化中消去。

- 端点拟合的一个 LSB 为 `q = (T[M−1] − T[1]) / (M−2)`。若跨度为零，无法拟合。
- 内部码 i = 1 … M−2 的 `DNL[i] = (T[i+1] − T[i]) / q − 1`。正值表示码宽偏大。两端饱和码的计数参与累计概率，但不评估这两个码的宽度。
- 转换点 k 的 `INL[k] = (T[k] − T[1]) / q − (k−1)`。首末 INL 均为零。内部码 DNL 之和应接近零，且 `INL[k+1] − INL[k] = DNL[k]`。这些等式可核对下标和单位，不能验证激励质量。

## 判断零命中和不确定度

若内部码零命中，估计宽度为零，对应 DNL = −1 LSB。先列为缺码候选。检查丢帧、位对齐、扫幅、采样相位和统计量，再改变采样比、增大样本量复测。用慢速单向扫描检查原始码序能否跨过该码。直方图丢失时间顺序，无法单独判定非单调跳码或迟滞。

若每次采样独立，某个理想码的命中概率为 p，则 L 次均未命中的概率为 `(1−p)^L`，计数相对标准差为 `sqrt((1−p)/(Lp))`。例如期望 100 次命中且 p 很小时，单码计数仍约有 10% 的相对随机波动。此量级估算不含端点拟合、跨码相关性和多码取极值的影响。重复相位、源失真和基准漂移也会破坏上述假设。记录分批复测的极值及对应码位，接近限值时保留不确定性。

## 运行码密度工具

在 ee-analog-precision 目录执行。示例为[四位斜坡计数表](../assets/ramp.csv)，故意让码 7 的计数为零，预期返回 1。

```sh
python3 scripts/histogram.py assets/ramp.csv --bits 4 --stimulus ramp \
  --min-expected-hits 500 --max-abs-dnl 0.8 --max-abs-inl 0.6 \
  --require-all-codes --csv transitions.csv
```

| 观察量 | 本例 | 判读 |
| --- | --- | --- |
| 首尾码计数 | 1600、1800 | 两端均有样本，不对这两个码评定 DNL |
| 理想内码计数 | 1000 | 达到示例设定的 500 次下限 |
| 最小 DNL | 码 7，−1 LSB | 零命中，需复测，超过 0.8 LSB 绝对值上限 |
| 最大 DNL | 码 8，+0.5 LSB | 1500 次命中，宽度为理想码宽的 1.5 倍 |
| INL 范围 | −0.5 至 +0.5 LSB | 满足 0.6 LSB 绝对值上限 |

### 输入与判定

- CSV 有 code 列时，每行代表一次十进制整数采样。另有 count 列时按计数表读取，同码多行相加。额外列会被忽略。汇总表默认要求逐码列出，缺失行视为证据不足。仪器明确只省略零计数行时才使用 --sparse。原始码流不需要这个开关。
- 默认码值从 0 开始。已解码为有符号十进制数时使用 --signed，报告保留原始有符号码值。例如 4 位为 −8 到 7。若已平移到 0 到 15 则省略此开关。--bits 取 2 至 32。逐码导出随分辨率指数增长，先用摘要检查大表。
- --stimulus sine 用于相位均匀的正弦输入。工具根据首尾命中比例拟合理想内码覆盖的电压区间，将区间等分，在正弦概率分布下计算最靠近波形中点的理想码期望命中数。斜坡则使用内部命中总数除以内部码数。--min-expected-hits 约束上述期望值，避免真实窄码或零命中码直接被当作整体样本量不足。请按允许误差和采样条件设置，此参数不保证统计置信度。
- --csv 按转换点输出。code 指进入该码的转换点，lower_edge_lsb 以首个转换点为零。最后一行 INL 为零，DNL 留空。证据不足时不写新 CSV，避免复用旧结果。zero_hit_ranges 中每对整数均包含两端。--require-all-codes 只检查码值是否出现。
- 缺少端点、内码、完整计数表或期望样本量不足时返回 3，此时 dnl 和 inl 为 null。输入或执行错误返回 2。已配置判据有超限时返回 1。满足要求或未指定判据时返回 0，未指定判据会标记 unrated。

## 双向阶梯扫描

直方图可用来选复测范围。若内部码 7 零命中，尝试覆盖进入 7 和离开 7 的转换点，用 `--transitions 7 8` 只检查这两个边界。若看到了 6 直接跳到 8，先减小步长并复核噪声和采集链。方向差满足要求也可能存在未命中的码。

### 采集记录

1. 在规定的参考电压、温度、通道、采样时序和源阻抗下，缓慢单调升高输入，再单调降低。每阶等待信号源和 ADC 建立，记录独立测得的输入与多次原始转换。两方向保持相同等待时间，复测时再增加等待时间，以区分动态建立误差和可重复的方向差。
2. 按[样例 CSV](../assets/staircase.csv)填写 direction、input_v 和 code。每次转换一行，同一阶须共用同一个输入电压数值。up 按电压递增，down 按电压递减，每方向一次扫描。不要按输出码排序。将实测电压在一阶内的变化、仪表误差等纳入输入误差界限。多轮扫描应分别处理。
3. 码 k 对应 k−1 到 k 的转换。默认无符号码，`--signed` 使用已经解码的有符号整数。按 [ADI 的转换点定义](https://www.analog.com/en/resources/technical-articles/inldnl-measurements-for-types-of-highspeed-adcs.html) 理解相邻码出现概率相等的边界。这里使用有限重复读数的严格多数作筛查，不拟合概率曲线。

### 判读规则

对每个方向，把少于 min-samples 的阶记入 sparse_steps 并排除。取严格过半数读数小于 k 的最高电压 A，再取严格过半数读数达到或超过 k 的最低电压 B。平票不支持任意一侧。缺边标记 not_bracketed，A ≥ B 标记 reversal，B − A 超过 max-step-v 标记 coarse。这些情况需补测。反向变化也可能由噪声、未充分建立或激励漂移造成。

若两方向都有可用区间，记上扫区间为 [Au, Bu]、下扫为 [Ad, Bd]。每个电压的绝对误差上界为 e。上扫减下扫的保守区间为 [Au − Bd − 2e, Bu − Ad + 2e]。区间跨零时绝对值下界取零。绝对值上界不超过规定值为 within，下界仍大于规定值为 over，其余为 unconfirmed。区间只计入步长和给定的输入误差，未包含有限次采样引起的统计置信度。方向差也不能单独证明器件固有迟滞。

unseen_internal_codes 列出各方向有效阶观测范围内未看到的相关内部码，独立于方向差判定。输出 max_abs_v 仅汇总双向区间可用的转换点。默认检查所有内部边界，单次最多 65536 个，较高分辨率用 --transitions 指定局部区间，不能将局部结果外推至全量程。

### 复跑示例

从仓库根目录运行。两条命令都预期返回 1。所有电压参数均使用 V。

```sh
python3 ee-analog-precision/scripts/staircase.py ee-analog-precision/assets/staircase.csv \
  --bits 2 --min-samples 3 --max-step-v 0.001 --input-error-v 0.0001 --max-hysteresis-v 0.002
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/staircase-project.json --out reports/adc-stairs
```

| 转换码 | 上扫区间 mV | 下扫区间 mV | 上扫减下扫 mV | 2 mV 判据 |
| --- | --- | --- | --- | --- |
| 1 | 5 至 6 | 5 至 6 | −1.2 至 1.2 | 满足 |
| 2 | 16 至 17 | 12 至 13 | 2.8 至 5.2 | 超限 |
| 3 | 26 至 27 | 24 至 25 | 0.8 至 3.2 | 待复测 |

合成样例的每阶 3 次读数只用于演示。返回 0 表示所选方向差全部满足，1 表示存在超限，2 表示输入错误，3 表示没有明确超限但仍有未确认项。超限和未确认项并存时，项目报告会保留两者。

### 给整轮转换判定设置置信度

默认的严格多数模式适合初筛。若每阶的重复转换可视为独立同分布，且各方向上达到或超过码 k 的概率随电压单调增加，可加 `--confidence 0.95`。预先确定电压阶、重复次数、候选转换码和置信度。不要根据观察结果反复加样直到通过。若先用直方图定位疑点，另采独立数据进行确认。强相关噪声、重复读取同一转换、热漂移或采样未建立时，名义置信度缺乏依据。

对每个方向、每个电压阶和每个选定转换码，分别数出小于 k 和达到或超过 k 的次数。设重复次数为 n，某侧票数为 s。以该侧概率不超过 0.5 为原假设，用 [二项分布单侧检验](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.binomtest.html) 计算最不利边界下的尾概率。工具使用整数计数比较，不需要安装 SciPy。

- 设整轮置信度为 C，比较次数 M = 2 × 选定转换码数 × 两方向电压阶总数。这里的 2 计入同一阶的两种判定方向。所有输入阶均计入 M，包括重复不足的阶。
- 采用 [NIST 介绍的 Bonferroni 同时推断方法](https://www.itl.nist.gov/div898/handbook/toolaids/pff/E-Handbook.pdf#page=2123)，每个单侧检验使用 (1−C)/M。只有从 s 到 n 的二项系数之和除以 2ⁿ 不大于这个门槛时，才支持该侧。各转换码之间无需相互独立。该方法可能较保守。
- 若全票一致仍不够，sparse_steps 标记 insufficient_votes。若有足够转换但两侧都达不到票数要求，该阶不提供该转换码的区间端点。通过检验的端点在 support 中保留实得票数、要求票数和样本数。statistics.required_votes 按 n 给出最少票数，null 表示全票也不足。min_unanimous_samples 同时考虑 --min-samples，只表示有机会给出判断所需的最低次数。
- 置信度约束的是整轮方向判定出现错误的风险。输入仪表误差仍通过 --input-error-v 单独给出。若无法确认概率单调性，需检查原始阶梯和回跳记录，不能据此声称器件单调。

从仓库根目录运行下面的命令。它沿用上例的三次重复，预期返回 3。

```sh
python3 ee-analog-precision/scripts/staircase.py ee-analog-precision/assets/staircase.csv \
  --bits 2 --min-samples 3 --max-step-v 0.001 --input-error-v 0.0001 \
  --max-hysteresis-v 0.002 --confidence 0.95
```

本例 M = 2 × 3 × 68 = 408，单侧门槛约为 0.000122549。全票时 12 次的尾概率约 0.000244，13 次约 0.000122，因此至少需要 13 次。已有三次读数给出的异常仍值得追查，三处转换均待独立复测。复制 CSV 记录不会增加独立样本量。项目计划中将 `"--confidence", "0.95"` 追加到 staircase 的 args。对比项目报告时，统计门槛或各阶重复次数的变化会触发判据变化提示。

### 采集前按检出率规划重复次数

前面的全票最低次数仅说明能否作出判定。若希望在有噪声时也经常取得足够票数，先用独立预实验估计某个电压阶的同侧概率 p。例如，在转换点上方某个电压，读数达到或超过 k 的概率为 0.9。在转换点下方则使用读数小于 k 的概率。用保守的规划假设，记录其来源。靠近转换点时 p 可能接近 0.5，此时增加同一阶的重复次数代价很高。

从仓库根目录执行，输出使用未占用的路径。

```sh
python3 ee-analog-precision/scripts/staircase_plan.py \
  ee-analog-precision/assets/staircase-plan.json --csv adc-steps.csv
```

[配置示例](../assets/staircase-plan.json) 使用 34 个递增的电压设定值 levels_v。导出清单先上扫再反向下扫，在最高电压分别安排两次采集。每行包含方向、设定值、等待时间、重复次数和需要的票数。清单只用于安排台架采集，不发送仪器指令。分析时另存实测电压和每一次转换结果，不要用设定值替代实测值。

| 字段 | 规划含义 |
| --- | --- |
| bits、signed、transitions | ADC 位数、码序、所选首末转换码（均包含） |
| confidence | 整轮方向判定置信度，按上节方法分配错误概率 |
| side_probability | 预先假定的同侧概率，须大于 0.5 且不超过 1 |
| target_power | 单个指定阶和转换码在假定概率下取得足够票数的目标概率 |
| min_samples、max_samples | 各阶统一的固定转换次数搜索范围，含两端 |
| settle_s、conversion_rate_hz | 每阶单独等待的秒数和有效转换速率。估算不含通信、切换和另行测量电压等开销 |

对每个重复次数 n，先确定整轮校正后的票数门槛 k，再计算二项分布下取得至少 k 票的概率，等价于 [SciPy 的 binom.sf(k−1, n, p)](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.binom.html)。按次数递增查找首个可行解。门槛跳变时概率可能降低，不能随意将推荐次数向上取整。若仪器只能按特定批量采集，将 min_samples 和 max_samples 都设为实际次数复核。

| 每阶转换次数 | 最少票数 | p = 0.90 时单侧检出率 |
| ---: | ---: | ---: |
| 32 | 27 | 90.56% |
| 33 | 28 | 89.39% |
| 34 | 28 | 95.19% |
| 35 | 29 | 94.48% |

示例整轮置信度与目标检出率均设为 95%。首个可行方案每阶 34 次，共 2312 次。每阶等待 2 ms，转换速率 10 kS/s，估计共 0.3672 s。目标检出率仅针对单一方向判断，无法保证所有转换点都能在指定步长内找到两侧端点。统计前提和实际建立时间仍需实测确认。采集开始前固定方案，避免边采边看结果决定何时停止。

返回 0 表示找到方案，1 表示在范围内无解，2 表示输入或输出错误。无解时 selected 为空且不写清单。best_tested 保存已搜索的可判定候选中检出率最高者，若连全票门槛也达不到则为空。项目工具名 staircase_plan，可给 selected.duration_s 设置额外的时间上限。规划通过只说明给定假设下方案可行。

### 对照固定计划核查实测记录

采集前保存一份固定配置和规划输出。将实测记录按时间顺序保存，同一步内共用同一个实测电压。传入规划配置或完整规划结果 JSON，两者都会按配置重新计算次数。传入规划结果时还会检查 selected 是否一致。此检查不能识别采集后人为更换配置，需另行保留带版本的实验记录。

```sh
python3 ee-analog-precision/scripts/staircase.py ee-analog-precision/assets/staircase.csv \
  --plan ee-analog-precision/assets/staircase-plan.json --setpoint-tolerance-v 0.0002 \
  --max-step-v 0.001 --input-error-v 0.0001 --max-hysteresis-v 0.002
```

示例故意使用先前每阶仅 3 次的记录。规划要求 34 次，预期 68 阶均不满足，退出 3。--plan 读取位数、码序、转换范围、样本量和置信度。不要重复传这些参数。先完成上扫，再执行下扫。--setpoint-tolerance-v 限制实测电压与设定值的绝对偏差，取值必须小于最小设定间距的一半。--input-error-v 描述测量误差界限，两者分别处理。匹配成功后仍用实测电压计算转换区间。

| plan_audit.issues 中的原因 | 含义 |
| --- | --- |
| missing | 计划中的电压阶没有匹配记录 |
| unexpected_voltage | 实测电压落在全部匹配范围之外 |
| ambiguous | 同一设定值匹配到多个不同的实测电压阶 |
| sample_count | 转换次数与固定计划不一致，少采和多采都需核实 |

偏差阶不参与投票，保留计划内的比较总数。错位的一阶可能同时产生 unexpected_voltage 和 missing，因此偏差记录条数与缺阶数不一定相等。只要存在偏差，incomplete 就为真。其他有效阶检出的超限仍会保留。三列 CSV 无法核实等待和采样间隔。有时间戳时可按下节复核。独立性与同侧概率需要另行验证。不要为凑齐次数复制、删选或事后追加读数。调查偏差后按固定方案重新采集。

### 核对阶梯切换和实际采样时序

参照 [ADI 精密信号链时序说明](https://www.analog.com/en/resources/analog-dialogue/articles/what-are-the-important-timing-factors-for-low-power-precision-signal-chain-apps-part-2.html) 核实 ADC 的采集、采样保持和转换阶段。按目标器件手册选取与采样瞬间对应的硬件事件。若时戳来自数据就绪、SPI 读出或主机收包，先核对转换延迟、流水线和排队抖动。无法对齐时保留三列原始数据，并注明未检查时序。

按[五列记录样例](../assets/staircase-clock.csv)准备 direction、input_v、code、step_s、sample_s。两种时间使用同一时基，单位 s。

- step_s 记录该阶激励实际切换的时刻，同阶所有行填写相同值。若下扫首阶保持上扫末阶的电压不变，需记录新一阶的起始事件，并独立执行计划等待。
- sample_s 记录各次采样时刻，阶内严格递增。新一阶必须开始于前一阶最后一次采样之后。时间戳倒序、重复、跨阶重叠和同阶切换时间不一致均按格式错误处理。
- plan 中的 settle_s 为首样最小等待，conversion_rate_hz 的倒数为目标周期。传入 --period-tolerance-s 指定允许的绝对周期偏差，等于边界时通过。先评估时钟精度和记录分辨率。只检查同一阶内的相邻间隔，跨阶切换和等待不计入周期误差。
- short_settle 表示提前采样，period 给出异常间隔总数和最差一对时间戳，no_interval 表示该阶不足两次采样。发生这些问题的整阶不参与投票，原计划比较次数不变。双倍间隔可能由掉点、触发暂停或时间戳错误造成，需另查硬件计数器。elapsed_s 只覆盖首阶起始到末次采样，不含最后一次转换完成和读出时间。

从仓库根目录运行[联查计划](../../ee-sim-verify/assets/staircase-clock.json)。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/staircase-clock.json \
  --only CLOCK-READ --out reports/adc-clock
```

[采集计划](../assets/staircase-clock.json) 对 12 位 ADC 中点设置双向各两阶，均有 8 次读数。示例要求至少等待 2 ms、阶内周期 100 ± 5 µs。上扫第二阶只等了 1.8 ms，下扫第二阶在 11.3 至 11.5 ms 间隔了 200 µs。共检查 28 个间隔，排除两阶后无法确定方向差，预期项目退出 3。

在三列 CSV 上指定 --period-tolerance-s 会得到 missing_timestamps 和证据不足。省略该选项且只提供三列时，保留原有数值判定，报告注明未核对时序。五列记录要求显式提供计划和周期容差。等待达标只表明留出的时间达到计划，仍需验证模拟输入实际建立到要求精度。

### 复核采样前的引脚电压

按 [TI 的 SAR 输入驱动算例](https://www.ti.com/lit/an/sbaa256b/sbaa256b.pdf#page=2) 区分采集时间、外部 RC 和采样开关的动态负载。同步采集 ADC 引脚电压和采样事件，核对探头电容、测量带宽、触发延迟与时基。额外的探头负载可能改变被测电路。引脚电压无法直接证明内部采样电容已经建立，需结合[多路复用建立模型](mux.md)或器件模型复算。

从 ee-analog-precision 目录运行。用临时目录接收 ngspice 输出，避免覆盖已有波形。末条命令预期退出 1。

```sh
model="$PWD/assets/staircase-pin.cir"
out="$(mktemp -d)"
(cd "$out" && ngspice -b "$model")
python3 scripts/staircase.py assets/staircase-pin.csv --plan assets/staircase-clock.json \
  --setpoint-tolerance-v 0.00005 --period-tolerance-s 0.000005 \
  --max-step-v 0.0005 --max-hysteresis-v 0.0005 --input-error-v 0.00001 \
  --pin-waveform "$out/pin.dat" --pin-window-s 0.00005 \
  --settling-band-v 0.00004 --pin-max-gap-s 0.000006
```

[合成阶梯记录](../assets/staircase-pin.csv)每阶等待 2 ms，采样周期 100 µs。[一阶 RC 网表](../assets/staircase-pin.cir) 用 10 kΩ 和 100 nF 驱动引脚，时间常数 1 ms。在 0.4 mV 阶跃后的第一个 50 µs 检查窗口，窗口起点距阶跃 1.95 ms。理想瞬时阶跃的残差约为 400 × exp(−1.95) = 56.91 µV。两次跳变共 8 个窗口超出 ±40 µV。保持其他参数不变，将副本中的电容改为 47 nF，32 个窗口都满足示例要求。电容取值仅用于验证一阶模型，实际设计还要复核反冲、噪声和驱动稳定性。

- --pin-waveform 接受首行 time_s,pin_v 的 CSV 或以 time 和 v(pin) 为列名的 ngspice 单时间轴输出，单位 s、V。时间严格递增，与 step_s 和 sample_s 共用时间原点。input_v 作为该阶独立测得的稳定参考电压，勿用同一段瞬态的均值替代。
- --pin-window-s 指定每次采样前的闭区间长度。工具检查区间内所有原始点及左右边界。只在相邻间隔不超过 --pin-max-gap-s 时线性插值边界。窗口早于该阶开始、波形没有覆盖完整窗口或间隔过大时记录 pin_coverage。减小仿真步长或提高采样率，核实未捕获的窄尖峰。
- --settling-band-v 约束窗口内相对 input_v 的绝对偏差。出现 pin_outside_band 时保留最差时刻和偏差。已观测越界返回 1，即使同时有覆盖缺口。存在越界或缺测的电压阶不参与方向差投票，方向差超限列表 failed 与引脚越界数 plan_audit.pin.outside_windows 分开记录。
- 对有效阶，每个转换端点的电压误差界限为 input-error-v 加 settling-band-v。本例为 10 + 40 = 50 µV，方向差区间向两侧各扩展 100 µV。前者应纳入参考电压和波形测量的误差预算，避免重复计入已给出的建立误差带。对单独引脚判据，需预先按测量不确定度留出余量。工具不会自动校正探头误差。
