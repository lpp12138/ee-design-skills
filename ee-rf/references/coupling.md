# 从四端口 S 参数核对近端和远端串扰

## 先确认接线与驱动方向

用两条单端互连的四个端点作为测量端口。将干扰线的两端编号为 1、2，受扰线的两端编号为 3、4。1 和 3 位于板的同一侧，2 和 4 位于另一侧。近端随干扰源的位置改变。按 [Keysight 四端口响应表](https://helpfiles.keysight.com/scopes/FlexDCA-UG/Content/Topics/TDR-TDT-Mode/Parameters/S-Parameters/b_available_s_parameters_db.htm)，Sij 的第二个下标 j 是激励端，第一个下标 i 是观察端。

| 驱动方向 | 干扰线直通 | 近端串扰 NEXT | 远端串扰 FEXT |
| --- | --- | --- | --- |
| 1 → 2 | S21 | S31 | S41 |
| 2 → 1 | S12 | S42 | S32 |

如果受扰线的接收器固定在 4 端，正向驱动时看 S41，反向驱动时看 S42。即便互连满足互易性，S31 与 S13 相等也不能推出 S31 与 S42 相等。换向后需重新取数。

## 取得可比较的扫频数据

1. 在板图上标出四个参考面，记录连接器、转接板和探头哪些包含在测量内。按目标频段做完整四端口校准，固定线缆位置。仿真模型与实测使用相同端口定义、参考阻抗和参考面。若夹具自身有跨通道耦合，独立的双端口去嵌无法消除这条路径。
2. 保持其余端口按各自参考阻抗匹配，逐端激励，导出完整复数单端 S4P。先检查两条直通路径 S21、S43 与接线图是否相符，再看串扰。部分仪器将同侧端口连续编号，需按实际端口映射选取矩阵元素。两组差分对间的差模串扰需要两对各自的四个单端端点，详见 [Keysight 端口编号与通道间串扰说明，第 3、13 页](https://www.keysight.com/us/en/assets/7018-01864/application-notes-archived/5989-8863.pdf#page=3)。
3. 使用相同源功率、中频带宽和平均次数，在测试端口分别接匹配负载，记录系统泄漏和噪声基线。接近基线时可减小中频带宽并复测，检查重复性。不能直接把两条 dB 曲线相减来扣除泄漏。[Keysight 校准说明](https://helpfiles.keysight.com/csg/m9485a/s3_cals/accurate.htm)指出，接近噪声底时隔离校准本身可能增加噪声。
4. 在峰值附近及限值变化处分段加密扫频。保留原始文件、校准面、端口图和最差频点。若限值低于系统可分辨水平，即使采样值均未超限也应标记证据不足。

## 读懂限值与接收端风险

按 `20 log10 |Sij|` 表示相对于入射波的耦合量，越接近 0 dB，耦合越强。若项目规定隔离度至少 40 dB，等价的耦合上限为 −40 dB。测得 −36 dB 时裕量为 −4 dB。若规范以直通波为基准，需另按规范做归一化。

结合 [KiCad 并行区间](../../ee-pcb-layout/references/crosstalk.md)定位候选区域。优先对照仅改变间距或并行长度的样板，保留相同连接器、过孔和回流路径。单个频域峰值无法确定耦合位置。要估算接收端尖峰电压或误触发风险，还需引入实际边沿、源阻抗、端接与接收器负载，用含相位的宽带模型求时域响应并复测。

## 在频变限值下检查双向串扰

从仓库根目录运行。把 `--ports` 后的四个编号依次替换为干扰线近端、干扰线远端、受扰线近端、受扰线远端。这里的两侧以正向激励为准。若同侧连接器编号为 1、2，另一侧为 3、4，且两条线分别接 1–3 和 2–4，则传入 `--ports 1 3 2 4`。

```sh
uv run ee-rf/scripts/coupling.py ee-rf/assets/modal.s4p ee-rf/assets/coupling.csv \
  --ports 1 2 3 4 --max-gap-hz 250e6 --trace
```

[示例 CSV](../assets/coupling.csv) 的首末行限定频带，在相邻行之间按频率 Hz 线性插值 NEXT、FEXT 的 dB 上限。只在原始扫频点检查 S 参数，两个方向共用限值。若规范按对数频率或分段跳变，先在每个实际扫频点提供对应限值。若两方向的要求不同，分别使用两份 CSV 并查看对应方向的路径结果。

| 方向和响应 | 耦合峰值 | 峰值频率 | 最差裕量 | 最差裕量频率 |
| --- | ---: | ---: | ---: | ---: |
| 正向 S31、反向 S42 | −20.016 dB | 3.25 GHz | −1.276 dB | 3.00 GHz |
| 正向 S41、反向 S32 | −24.018 dB | 5.00 GHz | −0.039 dB | 4.50 GHz |

本例两方向相同源于模型对称性。20 个带内频点中有 13 个超限，按频点去重，预期退出码 1。4.5 GHz 的 FEXT 超限很小，实测遇到这种情况应同时报告不确定度。不要依据这组稀疏样本推断两点之间的峰值。

- `paths` 中 `peak_db` 给出最大耦合，`margin_db` 取最小的“上限减耦合量”。`--trace` 保留逐点数据。理想零耦合时，对应的负无穷 dB 和正无穷裕量写为 null。
- 任一 CSV 拐点或端点没有同频样本，或最大间隔超过指定的 `--max-gap-hz`，均标记 `incomplete`。检查 `missing_mask_hz` 和 `max_gap_hz` 安排补扫。无超限但覆盖欠缺返回 3，有超限时仍返回 1。覆盖满足且各点均满足返回 0。频带内没有样本或输入无效返回 2。
- 仅接受各端口参考阻抗固定为正实数的单端网络。报告中 `z0_ohm` 始终按文件原始端口顺序列出。程序无法识别错接、噪声底、夹具串扰和参考面偏差。

## 从偶模、奇模参数重建四端口

[合成样例](../assets/modal.s4p) 假设两条均匀、对称、无损、无色散的传输线，各单端口参考阻抗均为 50 Ω。偶模阻抗 55 Ω、单程延迟 80 ps，奇模阻抗 45 Ω、延迟 76 ps。实际设计需由目标叠层的耦合线求解器提取两种模式的单线阻抗及对应长度的延迟。不要直接将差分阻抗作为奇模阻抗，也不要从铜边净距直接推导 S 参数。

```sh
python3 ee-rf/scripts/modal_line.py --even 55 80 --odd 45 76 \
  --stop-hz 5e9 --steps 20 > example.s4p
uv run ee-rf/scripts/passivity.py example.s4p --max-lossless 1e-12 --max-reciprocity 0
python3 -B -m unittest discover -s ee-rf -p test_coupling.py
```

对每种模式分别计算传输线的反射 r 和传输 t。令 k 为模式阻抗与单端口参考阻抗之比，θ = 2πfτ。单独驱动第一条线等价于等幅叠加同相和反相激励。参见 [Steer 耦合线端接分析](https://eng.libretexts.org/Bookshelves/Electrical_Engineering/Electronics/Microwave_and_RF_Design_II_-_Transmission_Lines_%28Steer%29/05%3A_Coupled_Lines_and_Applications/5.07%3A_Terminated_Coupled_Lines)。

```text
D = 2 cos θ + j (k + 1/k) sin θ
r = j (k − 1/k) sin θ / D       t = 2 / D
S11 = (r_even + r_odd) / 2     S21 = (t_even + t_odd) / 2
S31 = (r_even − r_odd) / 2     S41 = (t_even − t_odd) / 2
```

[ngspice 对照网表](../assets/modal.cir)使用两条独立的[理想传输线](https://ngspice.sourceforge.io/docs/ngspice-45-manual.pdf#page=687)，各用 2 V 交流源串联 50 Ω 形成单位入射电压，末端接 50 Ω。近端电压包含入射波，所以计算 S11 时要减 1。测试在 250 MHz 至 5 GHz 逐点比较四个复数响应的实部和虚部，同时核对生成器输出和仓库中的 S4P。

## 检查扫频分辨率的影响

将上述生成命令改为 `--steps 5000`，再用以下命令检查。这样可以在同一模型、相同限值下只改变扫频密度。

```sh
uv run ee-rf/scripts/coupling.py example.s4p ee-rf/assets/coupling.csv \
  --ports 1 2 3 4 --max-gap-hz 1e6
```

1 MHz 步进下有 4751 个带内样本，最差 NEXT 裕量为 −1.290 dB（2.885 GHz），最差 FEXT 裕量为 −0.0392 dB（4.481 GHz）。原先 NEXT 最差点与加密后相差 115 MHz。若要定位峰值、设计窄带修正或评估改板效果，应先做扫频收敛检查。工具仅在浮点舍入精度内对齐 CSV 和 S4P 坐标，缺失的频点仍需补扫。

需要把频域结果换成接收端电压时，参见[周期激励与四端口端接](edge.md)。
