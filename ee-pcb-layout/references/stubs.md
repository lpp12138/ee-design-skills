# 高速换层过孔的残桩和背钻

## 先找出没有承载信号的孔段

在叠层截面上标出孔壁镀铜的上下端，再标出信号实际接入的各层。假设通孔贯穿 L1 至 L10，而信号从 L3 进、L8 出，则 L1 至 L3 和 L8 至 L10 各有一段开路残桩。分别量两端，不能把长度相加后当成一根支节。若还有焊盘、测试点、铺铜连接或分支，先查清网络拓扑。未确认用途的孔段不能直接列入背钻表。

用压合后的铜层位置计算长度，记录位置基准和公差。等距层号不能代替实际层间距。对于连接器通孔，还要保留插针接触所需的镀铜长度。参见 [Cadence 从封装库到制板的背钻管理](https://www.cadence.com/content/dam/cadence-www/global/en_US/documents/tools/pcb-design-analysis/pcb-west-2016-40-managing-backdrill-cp.pdf)。

## 估计第一处陷波

把残桩视为并接到信号路径的均匀无损开路传输线。单程延时为 τ，支节特性阻抗为 Z₀，则接入点看到的支节阻抗为 −j Z₀ cot(2π f τ)。在四分之一波长处，开路末端在接入点呈现低阻抗，可能令传输出现深陷波。参见 [Cadence 过孔选择与四分之一波长谐振](https://resources.pcb.cadence.com/blog/km-the-hidden-cost-of-via-choices-in-high-speed-designs)。

```text
τ_ps ≈ L_mm × √ε_eff / 0.299792458
f₁_GHz ≈ 250 / τ_ps ≈ 74.9481 / (L_mm × √ε_eff)
```

例如有效相对介电常数为 4，1.5 mm 残桩的首个谐振约为 25 GHz。残桩长度和有效介电常数都取上界时，得到该近似模型中的最低频率。零长度表示这一端没有开路支节，仍需检查过孔本身的阻抗突变。有效介电常数受局部场分布影响，板材标称 Dk 只能作为注明来源的近似值。

陷波之前也可能出现反射。用项目规定的通道评估频段、回损和插损模板判读，不能仅凭陷波高于奈奎斯特频率就判定合格。[TI SPRAAR7J 第 3.6、3.7 节](https://www.ti.com/lit/an/spraar7j/spraar7j.pdf#page=11) 在其高速接口指南中建议残桩短于 15 mil（0.381 mm），并讨论了更长残桩的背钻。采用该值前先核对具体器件和接口要求。

## 从筛查到复核

1. 将每个疑点落实到网络、孔中心坐标、钻孔层对、信号接入层和残桩所在侧。分别核对差分对两侧的孔长、反焊盘和[回流过孔](guide.md#核对换层回流过孔)。没有残桩也可能存在回流绕行。
2. 比较调整换层位置、采用盲埋孔和背钻后的几何。与板厂确认进钻面、目标层、最大残留、控深与层位公差、扩孔直径及周边铜间距。分别核对钻浅时的最长残留和钻深时的有效连接。设计估算长度不能直接作为钻机指令。参见 [Cadence 背钻定义和铜间距](https://community.cadence.com/cadence_blogs_8/b/pcb/posts/why-move-up-to-allegro-17-2-2016-new-enhanced-backdrill-capability-reason-4-of-10)。
3. 对关键过孔建立包含焊盘、孔壁、反焊盘、回流孔、邻近铜和介质的三维模型。比较处理前后相同参考面、相同端口归一化的 Sdd21、Sdd11 和差模转共模 Scd21。核对端口配对与极性，记录最差频点。参见 [Cadence 差分过孔阻抗与混合模式参数](https://resources.system-analysis.cadence.com/signal-integrity/msa2021-what-determines-differential-pair-via-impedance-in-a-pcb)。
4. 用同叠层测试条做去嵌后的 VNA 测量，将陷波位置与模型对照。用切片确认残余孔壁长度，区分制程偏差、测试夹具和模型简化造成的差异。

## 从 KiCad 提取并复算

在仓库根目录运行。首条命令预期返回 1，第二条命令在 20–30 GHz 间以 1 MHz 间隔扫频。

```sh
uv run ee-pcb-layout/scripts/stubs.py ee-pcb-layout/assets/stubs.kicad_pcb ee-pcb-layout/assets/stubs.json
ngspice -n -b ee-pcb-layout/assets/stubs.cir
```

[四层示例](../assets/stubs.kicad_pcb)的 DP 从顶层经 In1.Cu 到底层，DM 从顶层直接到底层。[配置](../assets/stubs.json)的 nets 列出要检查的信号，depth_mm 给出所有铜层沿板厚方向的深度，按同一基准从顶到底递增。这里采用 0、0.2、1.4、1.6 mm，实际工程应从板厂压合表填写。effective_er 取 4，max_effective_er 取 4.41，extra_length_mm 给每段非零残桩加 0.05 mm 的单侧长度余量。后两项省略时只算标称值。min_notch_ghz 为本项目自定的频率下限，示例取 30 GHz。

| 信号与孔中心 (mm) | 走线层 | 未用孔段 | 标称首次陷波 | 最差角点 |
| --- | --- | --- | ---: | ---: |
| DP (15, 10) | F.Cu 至 In1.Cu | 底侧 1.4 mm | 26.767 GHz | 24.614 GHz |
| DP (17, 10) | In1.Cu 至 B.Cu | 顶侧 0.2 mm | 187.370 GHz | 142.758 GHz |
| DM (14, 16) | F.Cu 至 B.Cu | 无 | — | — |

[ngspice 网表](../assets/stubs.cir)在匹配的 50 Ω 通道上并接一根单程延时 9.339795 ps 的开路线，对应第一处 DP 残桩。以 2 × |Vout| 恢复相对匹配直通的传输幅度，最低点约为 26.767 GHz。这项对照只复核理想支节公式，未建模两处过孔的相互作用。极高频的数值尤其依赖材料色散和几何模型。另见 [TI SCAA082A 第 17 页](https://www.ti.com/lit/an/scaa082a/scaa082a.pdf#page=17)。

- max_corner_length_mm 为介电常数上界下允许的总残桩长度，示例为 1.190 mm，已包含需留给制程的空间。扣除 0.05 mm 后，标称几何长度应控制在约 1.140 mm 以内。脚本不生成钻孔深度。
- 只按同网线段和圆弧的端点与过孔中心重合识别接入层，按孔的声明层对计算，假设孔壁连续且未经背钻。焊盘、铜区、线段中途接触、实际控深钻和通孔插件需另核。对已经背钻的板，应使用板厂残留数据重新建模。
- 两个接入层都在孔跨层范围内才计算。缺孔、重叠同网孔、多接入层或端点不足会标记 incomplete。所有已查孔满足且证据完整时返回 0，存在低于下限的孔返回 1，配置错误返回 2，仅缺证据返回 3。无残桩时最低频率为 null。
