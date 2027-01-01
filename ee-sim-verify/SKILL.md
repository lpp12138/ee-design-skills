---
name: ee-sim-verify
description: 执行电子硬件仿真、项目批量验证、板卡版次回归对比和 Markdown/JSON 验证报告，用 ngspice 比较传输线反射、PDN 阻抗和采样建立，用 scikit-rf 检查 Touchstone S11、S21、四端口混合模 SDD21、SCD21、对内偏斜、幅相不平衡、群延时和双边限值，分析 EMI 扫描 CSV，规划 ERC/DRC、场求解与实测关联。
---

先明确待验证指标、单位、工况、阈值出处与参考面。根据 [工具与判读](references/tools.md) 选择模型。使用本技能目录作为工作路径，项目数据和新模型使用绝对路径，保留原始数据。缺少模型时先做带明确假设的灵敏度分析。

- 验证本仓库自身的工具变更时，从仓库根目录按 [本地验证说明](../tools/README.md) 运行 make test 或 make verify，分别记录原生板级检查和全波仿真的结果。
- 多项检查需要统一复跑或输出验收表时，按 [项目验证计划](references/project.md) 运行 scripts/project.py。双端口群时延使用 group_delay，可用 input_from 接收 cascade 或 deembed 的 S2P，按原始和复测频点核对覆盖并排除插值点。默认串行，独立检查可用 `--jobs 4 --progress` 并行并观察进度。为各检查指定不同的导出路径。长仿真可按日志耗时用 `--timeout 秒数` 设置单项时限，计划中的 `timeout_s` 优先。超时记为执行异常。用 `--only ID` 或 `--rerun-from 旧报告.json` 复跑指定项和上游，另存报告。局部结果只覆盖这次执行的检查。在同一计划中用 input_from 连接噪声源或双通道相量与扼流圈模型，也可把差模插损的阻抗表传给交互检查。单端口原始数据用 osl → feed → match_loss 串联校准、馈线去嵌和匹配预算，分别记录各参考面判据。有扫频要求时在 sweep 中列出必须直接采样的频点和最大间隔，检查插值点来源和覆盖缺口。用 scripts/retest.py 从报告生成各输入的复测频点清单，比较两版时用 --align-with 统一直接采样网格。逐条保留测量条件和判据来源，检查未评级与证据不足的项目。
- 普通频率复测清单按 [分段扫频表](references/project.md#把复测清单转换为分段扫频表) 运行 scripts/segments.py。核对每段点数、每批段数、每批总点数（--max-batch-points）和单点采集能力。用 [频率回读检查](references/project.md#核对分段扫频回读与漏点重测) 运行 scripts/audit_segments.py，复核批次和来源后再补测，用 --supplement 按顺序归并各轮回读。
- I/Q 扫频存在超限、缺测或校正异常时按 [单音复测清单](references/project.md#导出-iq-单音复测清单) 运行 scripts/retest.py --iq。先确认标定可用，再核对有符号频偏和录制区间。
- 测试券超限、测量区间跨界或波形覆盖不足时，按 [导出测试券复测清单](references/project.md#导出测试券复测清单) 运行 scripts/retest.py --coupons。复测时保留券号和原始判据。
- 对比改板前后结果时按 [对比两版报告](references/project.md#对比两版报告) 运行 scripts/compare.py。逐项确认测量面、工况和判据，报告新增超限、超限消除、裕量变化与缺失检查。射频稳定性对比同时检查旧失败点漏测和失败频点迁移。按 [补扫清单](references/project.md#导出放大器稳定性补扫清单) 合并缺失带边、必测频点和两版扫频间隔。已知仪器步进时用 --frequency-step-hz 重新规划，按首个可用刻度和上限指定 --frequency-start-hz、--frequency-stop-hz 并检查 unresolved。对齐另一台仪器时用 --peer-frequency-step-hz 和对应量程参数。
- 处理差分通道或频率相关延迟时，先读 [四端口与群延时](references/mixed.md)，确认单端端口映射、极性和参考面。
- 从背钻切片复核模式转换时用[四端口回读计划](references/project.md#从背钻切片复跑四端口回读)，核对导出组合和全频带回读差值。
- 诊断差模转共模时，按 [对内偏斜与幅度不平衡](references/skew.md) 运行 scripts/skew.py，核对两腿响应和相位可信区间。按 --max-abs-skew-ps 和 --relative-phase-error-deg 判定偏斜预算。与玻纤试片对照时使用 n_minus_p_ps。单独记录虚拟补偿，按原始响应判定。与外部 S4P 对照时按[四端口复数误差](references/skew.md#对照外部四端口文件)核实两组端口、参考面和插值跨度。
- 运行 scripts/check.py 取得 JSON。记录输入版本、工具版本、扫描范围、样本间距、最差值与位置、限值和裕量。没有限值时只报告数值。
- 用手算极限或已知标准件核对量级。将频率步长或时间步长减半复跑，直到结果变化小于项目允许的数值误差。检查峰值附近、边界及未采样区。跨角点比较使用一致定义。
- 输出分列呈现模型预测、版图提取、板级实测和规范判定。报告假设和未覆盖工况。若结果冲突，先核对端口、单位、校准、探头、激励和寄生参数，再修正模型。
