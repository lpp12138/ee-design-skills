# 从示波器 CSV 分析电源瞬态与稳态纹波

在技能目录中运行。输入使用带表头的 UTF-8 逗号分隔文件。默认 time_s 列以秒计，严格递增，voltage_v 列以伏计。用 --time-col 和 --voltage-col 指定其他列名，先剔除仪器元数据并换算单位。测量相对目标电压的跌落和过冲时保留直流分量。记录负载阶跃、触发、测点、带宽、探头与采样率。

```sh
python3 scripts/rail.py assets/rail.csv --target-v 3.3 --start-s 0 --band-mv 20 --hold-s 2e-6 --max-settle-s 4e-6
python3 scripts/rail.py assets/rail.csv --target-v 3.3 --start-s 4e-6 --end-s 7e-6 --max-pkpk-mv 10
```

- 首条分析合成负载阶跃。最低 3.22 V，低于目标 80 mV，最高 3.34 V，高于目标 40 mV。1 µs 时进入 ±20 mV 带，2 µs 时再次越界，3 µs 起保持到窗口结束，观察到 4 µs，满足至少保持 2 µs 的要求。相对 4 µs 的建立时间上限，裕量 1 µs。
- 第二条只分析稳态四个样点。峰峰值 10 mV，去均值交流 RMS 为 5 mV。RMS 按样点等权计算，非均匀采样时不等同于时间加权 RMS。含负载跳变的全窗峰峰值不代表稳态纹波。
- --start-s 和 --end-s 为闭区间，默认用首末样点。以起点作为阶跃时刻。建立时间取最后一次越界后直到窗口结束一直在带内的首个样点相对起点的时间。若全窗在带内，则从首样点算。带边允许，样点间不插值。检查 max_gap_s，稀疏采样可能漏掉短暂越界。未满足保持时长时 settling_s 为 null。
- 退出 0 表示所给限值均满足或未评级，1 表示已观察到超限，2 表示输入问题，3 表示设定了建立时间限值但观察不足，需延长采集。若截止时或此后仍有越界点，即使无法确定建立时间也返回 1。所有门限来自示例假设，实测按项目要求设置。

## 非均匀采样与积分窗口

先按 [TI SLVAF30 第 2 节](https://www.ti.com/lit/an/slvaf30/slvaf30.pdf#page=3) 核对输出电容端的探测位置、探头接地路径和带宽。记录是否限带，保留原始采样率和导出方式。带宽不同的记录可能包含不同的开关尖峰。下列积分以导出的样本为依据，无法还原仪器滤掉或漏采的尖峰。

从仓库根目录运行 [非均匀采样示例](../assets/rail-irregular.csv) 和工程报告。

```sh
python3 ee-power-emi/scripts/rail.py ee-power-emi/assets/rail-irregular.csv --target-v 3.3 --max-gap-s 3e-6 --max-time-ac-rms-mv 3.5 --max-pkpk-mv 12
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/rail-ripple.json --out ripple
```

示例为一个 4 µs 的三角波周期，从 3.300 V 用 1 µs 上升至 3.312 V，再用 3 µs 下降。上升段额外采了两点。样点等权平均值 `mean_v` 为 3.3042 V，`ac_rms_mv` 约为 4.490 mV。分段线性时间平均值 `time_mean_v` 为 3.306 V，`time_ac_rms_mv` 为 12 / √12 ≈ 3.464 mV。显式选项 `--max-time-ac-rms-mv` 只约束后一种交流有效值。示例限值用于验证算法，实际按验收规范选择测量定义。

对窗口内首末实测点之间的相邻点做线性插值。时间均值按各段两端电压的平均值乘以段长求和，再除以总时长 `span_s`。设某段两端减去时间均值后的电压分别为 u、v，该段平方积分为 Δt × (u² + uv + v²) / 3。累加后除以总时长并开方。即使采样均匀，这一模型也可能与样点等权 RMS 不同，例如前述四点示例中的线性斜坡。积分只覆盖实测点间区间，不向窗口边界外推。

- `--max-gap-s` 指定允许的最大间隔，须为正数，恰好等于上限时接受。检查相邻实测点，也检查请求窗口边界到首末样点的未覆盖时长。原有 `max_gap_s` 仍只统计相邻实测点，超限列表 `gaps` 另列起止时间和时长。
- 一旦间隔超限，时间积分、保持时长和建立时间均留空，`incomplete` 为真，返回 3。已实测峰峰值超限或截止时及之后仍有越界点时返回 1，同时保留覆盖不全标记。未指定间隔上限时不做断档判定，应根据待观察的最窄事件及实际采样能力设置。

## 每次欠压或过压持续多久

在工程已给出电压门限和单次允许越界时长时，从仓库根目录运行下面的命令。两条命令均预期返回 1。此例的数值只用于测试算法。

```sh
python3 ee-power-emi/scripts/rail.py ee-power-emi/assets/rail.csv --target-v 3.3 --max-gap-s 1e-6 --below-v 3.28 --max-below-s 1.5e-6 --above-v 3.32 --max-above-s 1e-6
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/rail-events.json --out rail-events
```

- `--below-v` 与 `--above-v` 是绝对电压，可独立使用。只统计严格低于或高于门限的连续片段。回到门限即结束，下一次越界另计。相邻样点间用直线求交。与建立时间按样点判定的规则不同，越界时长依赖线性插值模型。
- `--max-below-s` 与 `--max-above-s` 按单次越界时长验收，等于上限时接受。仅指定门限可列出事件，不自动设置时长要求。示例中 3.28 V 以下从 −0.75 µs 持续到 1 µs，最低点 3.22 V，时长超出 0.25 µs。3.32 V 以上持续 1 µs，裕量为零。
- JSON 的 `excursions.below` 和 `excursions.above` 各自列出事件清单、最长观测段、累计观测时长和截断段数。每段给出起止、持续时间、极值与时刻、越过门限的幅度。最长段不一定包含全窗最严重的电压偏差。
- 窗口开头已越界、末尾仍越界或事件被采样缺口切断时，观测时长只给下界。断档两侧分别计段，不能直接当成两次独立故障。单个孤立越界样点的可观测时长为零。下界已超过上限时保留超限，否则标为证据不足。补采时应保留越界前后的正常电平。默认使用单一门限。需要区分触发和恢复时，按下节配置迟滞。

## 监控器迟滞与门限附近的反复越界

参考 [TI 电压监控器常见问题 SLVAE47A](https://www.ti.com/lit/an/slvae47a/slvae47a.pdf#page=11) 核对上升和下降门限。按目标器件手册和实际分压网络，将触发、恢复门限换算到 CSV 的测点。这里采用理想迟滞比较器，不包含器件内部去毛刺、传播延迟或复位保持定时。验证实际 RESET 行为还应同步测量输出引脚。

从仓库根目录运行两条命令，预期均返回 1。示例门限仅用于展示算法。

```sh
python3 ee-power-emi/scripts/rail.py ee-power-emi/assets/rail-hysteresis.csv --target-v 3.3 --max-gap-s 1e-6 --below-v 3.28 --below-release-v 3.30 --max-below-s 3e-6 --above-v 3.32 --above-release-v 3.30 --max-above-s 3.5e-6
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/rail-hysteresis.json --out rail-hysteresis
```

| 状态 | 进入 | 恢复 | 示例结果 |
|---|---|---|---|
| 低压 | 严格低于 3.28 V | 达到或高于 3.30 V | 0.5 至 4 µs，超过上限 0.5 µs |
| 高压 | 严格高于 3.32 V | 达到或低于 3.30 V | 4.5 至 8 µs，恰好达到上限 |

两个方向分别计算。省略恢复门限或令其等于触发门限时使用单门限规则。启用迟滞后，单次时长上限约束从触发到恢复的连续状态。JSON 中 `excursions.below.strict` 和 `excursions.above.strict` 另列无迟滞的观测段数、最长时长、累计时长及截断段数。示例两次低压之间只回到 3.29 V，故无迟滞时最长为 1.35 µs，启用迟滞后连续维持 3.5 µs。

每个连续采样片段独立确定初态。首样点位于迟滞带内（含触发门限，不含恢复门限）时无法从该点推断此前状态，`unknown_starts_s` 列出这些时刻。此时即使未观测到新触发也标记证据不足。若随后明确越界，则从此次交越起算已知时长下界，直至恢复。要确认完整时长，需向前补采到已知恢复状态。

## 去毛刺与复位释放定时

可参考 [TI TPS3899 数据手册第 13 页](https://www.ti.com/lit/ds/symlink/tps3899.pdf#page=13) 区分检测延时与复位释放延时。下列参数为演示值。先确认器件已完成上电、复位初始已释放、没有其他复位源，再按手册核对实际时序和容差。工具只对已采集的电压做理想逻辑推算，不能代替 RESET 引脚测量。

从仓库根目录运行。示例两条命令均返回 1。

```sh
python3 ee-power-emi/scripts/rail.py ee-power-emi/assets/rail-hysteresis.csv --target-v 3.3 --below-v 3.28 --max-gap-s 1e-6 --sense-delay-s 1e-6 --reset-hold-s 1.5e-6 --max-reset-s 3e-6
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/rail-reset.json --out rail-reset
```

1. 同时给出 `--sense-delay-s` 和 `--reset-hold-s` 启用推算，时间单位为秒，可设为零。至少给出一个方向的电压门限，可叠加前述迟滞。两方向共用一个计时器，任一故障有效即计时，重叠或首尾相接的故障合并。
2. 连续故障短于检测延时才被过滤，恰好达到时计为触发。复位有效后，必须连续正常达到保持时间才释放。保持期间再次出现故障，即使很短也重新计时。恰逢释放时刻的故障按连续复位处理。这是模型约定，器件若有独立计时器或其他重触发规则须另行验证。
3. 示例第一次欠压始于 0.5 µs，复位于 1.5 µs 生效。第二次欠压在释放前到来，至 3.6 µs 恢复。随后保持 1.5 µs，于 5.1 µs 释放，连续复位 3.6 µs，超过 `--max-reset-s` 指定的单次上限 0.6 µs。
4. `reset.pulses` 记录各脉冲的起止、持续时间和关联故障，`sources` 中的序号从 0 开始，`reset.filtered` 列出被滤掉的故障。输入有断档或故障初态不明时暂停推算。记录结束时检测尚未完成或复位尚未释放，标记覆盖不全。已观测时长下界超限仍返回 1。若仅需检测所有复位触发，直接检查 `reset.count`，零宽度的边界触发也会计数。

## 用同步 RESET 波形核对预测边沿

用同一时基同步采集电压和 RESET 引脚，校正通道时差，保留触发前和复位释放后的稳定区间。按验收规范选择引脚电压门限与时间容差。确认采样步长和带宽足以分辨待测边沿及短脉冲，特别留意开漏上拉造成的缓慢上升。示例数据为人工构造的分段直线，采样间隔与容差仅用于算法演示，实际记录不能仅凭线性插值保证时间精度。

从仓库根目录运行 [双通道示例](../assets/rail-pin.csv)。两个命令均预期返回 1。

```sh
python3 ee-power-emi/scripts/rail.py ee-power-emi/assets/rail-pin.csv --target-v 3.3 --max-gap-s 1e-6 --below-v 3.28 --sense-delay-s 1e-6 --reset-hold-s 1.5e-6 --reset-col RESET_N --reset-active low --reset-threshold-v 1.65 --reset-tolerance-s 2e-7
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/rail-pin.json --out rail-pin
```

- 在定时模型参数之外，同时指定独立电压列、有效极性（low 或 high）、交越门限、双边沿时间容差和最大采样间隔。门限两侧做线性插值。恰好落在门限上的单点，须有两侧样点证明交越方向。
- 仅在记录完整、交越明确且脉冲数量相同时按时间顺序逐一比较。JSON 的 `reset_pin.edges` 中 `index` 从 0 开始，`delta_s` 等于观测时间减预测时间，正值表示偏晚。示例中生效沿均为 1.5 µs，释放沿预测 5.1 µs，观测 5.5 µs，偏晚 0.4 µs，超出容差 0.2 µs。
- 数量不一致返回 1，`count_delta` 为观测数减预测数，不推断具体哪次漏触发或多触发。双方都无脉冲时 `both_idle` 表示数量一致，没有验证任何边沿。数量相同也不能排除漏触发和额外触发彼此抵消。
- 断档、截断或门限停留等歧义会暂停边沿核对，原始分段值仅供排查。结合 `reset_pin.status` 和整个报告的 `incomplete` 判读。原有 `--max-reset-s` 仍限制模型脉冲时长。若还需要约束引脚脉宽，在工程配置中给 `reset_pin.measured.longest_s` 设置上限。

## 每个 RESET 脉冲的最短和最长宽度

在同一份同步采集文件中，可以只测引脚有效电平宽度，不启用复位模型。以下第一条命令预期通过，第二条工程示例收紧上限并同时检查模型边沿，预期超限。

```sh
python3 ee-power-emi/scripts/rail.py ee-power-emi/assets/rail-pin.csv --target-v 3.3 --max-gap-s 1e-6 --reset-col RESET_N --reset-active low --reset-threshold-v 1.65 --min-pin-s 3e-6 --max-pin-s 4e-6
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/rail-width.json --out rail-width
```

- `--min-pin-s` 和 `--max-pin-s` 可单独或同时指定，边界相等通过。检查每一段引脚有效电平。JSON 的 `reset_pin.widths.min` 和 `max` 分别报告最差段、起点和裕量。`--max-reset-s` 继续约束模型预测时长。
- 示例中生效沿偏差为零，释放沿偏晚 0.4 µs，均在 ±0.5 µs 内。观测低脉宽为 4 µs，超出工程示例上限 0.2 µs。边沿和脉宽分别判定。
- 未观察到任何脉冲时，无法验证宽度。截断段只可用来证明超过上限，不能用来证明短于下限。其余完整段的明确违规仍然保留。门限交越有歧义时暂停整条记录的脉宽验收。
