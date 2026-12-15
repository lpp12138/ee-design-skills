# 用多组端接辨识传导噪声源

## 先确认换端接后仍是同一个源

在变换器与待评估滤波器的交界处定义参考面。按 [IEICE 图 3 的诺顿模型](https://www.jstage.jst.go.jp/article/elex/advpub/0/advpub_20.20230542/_pdf#page=2)，每个频点用电流源和并联导纳描述端口。改变噪声传播路径上的已知交流端接，保持输入电压、直流输出负载、开关频率和控制模式一致。线缆与 LISN 的复阻抗要折算到同一参考面。

每次都[同步采集两线](modes.md)，校正通道增益和延时。跨记录用同一开关边沿或独立参考通道对齐相位。若触发点漂移 Δt，频率 f 处相位误差的绝对值为 360° × f × |Δt|。仅有幅度谱无法直接代入复数方程。

对单一独立模式，令负载电流 Iₗ 流出变换器，则 Iₗ = Iₙ − YₛV。两次测量给出 Yₛ = −ΔIₗ/ΔV。若该模式的电压变化接近重复测量误差，源导纳就难以辨识。增加端接差异，分别检查共模、差模的响应，并留一组未参与拟合的端接检验预测。

[APEC 混合模建模论文](https://pemic.org/digismps/apec2018/154_2195.pdf#page=3)指出，端接变化也会影响纹波和开关振铃。若留出组误差明显，先复查相位与工况，再检查源内部的模式耦合是否超出独立模态模型的适用范围。

## 用三组负载拟合，第四组验证

在仓库根目录运行以下命令。第一步验证合成模型并写出带源阻抗的 CSV，预期返回 0。第二步复用该文件预测[四端口扼流圈](choke.md)输出，原端接下正线在 0.8 MHz 约为 59.84 dBµV，超出演示目标，预期返回 1。

```sh
uv run ee-power-emi/scripts/norton.py ee-power-emi/assets/norton.csv \
  --reference ref --min-spread-uv 2 --max-error-uv 1 --export reports/source.csv
uv run ee-power-emi/scripts/choke.py ee-power-emi/assets/choke.json \
  --capture reports/source.csv
```

[输入表](../assets/norton.csv)每行对应一个频点和一组端接。各频点单独求解，不插值。

| 列 | 定义 |
|---|---|
| hz、state、role | 正频率、该频点唯一的端接名、fit 或 check |
| load_plus_re、load_plus_im | 正线到参考点的复负载，Ω |
| load_minus_re、load_minus_im | 负线到参考点的复负载，Ω |
| v1_re_v、v1_im_v、v2_re_v、v2_im_v | 正线和负线的复电压，V RMS，共用时间原点 |

也可将输入文件替换为 JSON 清单。下例各 capture 为相对清单所在目录的 [modes.py](modes.md) 频谱 CSV。每个文件采用相同的频率栅格，含复相量和 status。随频率变化的负载用表内成对阻抗列覆盖清单常数。示例中 rc.csv 须提供 load_plus_re 和 load_plus_im。检查频率是否完全一致，避免把两个略有不同的数值拆为两组。

```json
{
  "ref": {"role": "fit", "capture": "ref.csv", "load_plus": [45, 0], "load_minus": [55, 0]},
  "low": {"role": "fit", "capture": "low.csv", "load_plus": [16, 0], "load_minus": [24, 0]},
  "high": {"role": "fit", "capture": "high.csv", "load_plus": [90, 0], "load_minus": [82, 0]},
  "rc": {"role": "check", "capture": "rc.csv", "load_minus": [60, 0]}
}
```

### 从电压算出源阻抗

先按每线 I = V/Z 计算向负载流出的电流，再对电流、电压分别取两线半和、半差。对每个模式，将 fit 行的电压和电流分别减去复均值得到 ΔV、ΔI。对复数直线做等权最小二乘。

```text
spread = √mean(|ΔV|²)
Yₛ = −Σ(conj(ΔV) ΔI) / Σ|ΔV|²
Zₛ = 1/Yₛ
Iₙ = mean(I + Yₛ V)
```

cm 和 dm 下的 z_re、z_im 为每线源阻抗，单位 Ω。i_re_a、i_im_a 为每线模态诺顿电流，单位 A。residual_ua 表示各次反推电流相对均值的 RMS 偏差。用拟合的两种模态电流与导纳还原两线方程，接入每组 check 负载，比较每线 |V预测 − V测量|。这种比较同时考虑幅度与相位。拟合假设两个模式在源内部相互独立，允许负载不对称。电压误差还会影响横坐标和反推的负载电流，简单最小二乘可能有偏，需用独立负载检验。

[ngspice 网表](../assets/norton.cir)采用两路相位不同的交流激励。两线各有 100 Ω 并联 1 nF，跨线接入 0.095 S 与 2 nF，故每线共模导纳为 0.01 + jω·1 nF，差模导纳为 0.2 + jω·5 nF。验证负载正线为 33 Ω 并联 2 nF，负线为 60 Ω。电压实部和虚部分别取整到 0.1 µV。

| MHz | 共模源阻抗 Ω | 差模源阻抗 Ω | 验证组较大误差 µV |
|---:|---:|---:|---:|
| 0.8 | 79.82 − j40.15 | 4.919 − j0.617 | 0.031 |
| 1.6 | 49.74 − j50.00 | 4.708 − j1.182 | 0.044 |
| 2.4 | 30.53 − j46.05 | 4.384 − j1.650 | 0.089 |

![仅给两线验证相量增加相同延时后，较高频率更早越过示例误差上限](../assets/norton.svg)

保持 fit 不变，把 check 两线的复电压同时乘 exp(−j2πfΔt)。当 Δt 为 200 ps，三个频点的最大误差约为 0.80、1.42 和 1.86 µV。两线间相对相位没变，跨记录的时间原点已经改变。复测时可先重复采集同一端接，估计同步精度和底噪，据此设定离散度门槛与验证误差预算。图中的 1 µV 仅用于演示。

### 如何处理缺测和误差

- 每频点至少需要两组不同的 fit 端接和一组独立 check。--reference 指定要连同拟合阻抗一起导出的实测直通状态，必须属于 fit。后续 choke.py 用该行电压与阻抗重新计算驱动，因此与多组平均的诺顿电流可能略有差异。
- 任一模式的 spread_uv 小于 --min-spread-uv、缺失参考、校准不可用或验证端接重复使用拟合负载时，查看 reasons 并补测。若只有两个拟合点，即使残差接近零也应检查留出误差。
- 最大逐线复电压误差超过 --max-error-uv 时退出 1，缺少充分证据且无已知超限时退出 3，输入错误退出 2，全部通过退出 0。导出表保留问题频点及状态，仅 ok 行填入复数值。结合 accepted 核对计划频点总数，整段缺失的频率无法由输入自行推断。
- 运行 `python3 -m unittest discover -s ee-power-emi -p test_norton.py`，核对网表电压、理论模态阻抗、独立预测、相位偏差与下游回放。实际设备还需检查温度、偏置和模式变化。

## 辨识源内部的模式转换

如果独立模态模型的留出误差集中在不对称端接，先复查触发、通道校正和工作点，再考虑源内部的交叉导纳。关于变换器传导发射的多端口等效方法，参见 [IEEE 综述](https://ieeexplore.ieee.org/document/9226411)。以下工具用复数最小二乘拟合四个导纳和两个诺顿电流，允许两个转换方向不同。默认仍用前述独立模态模型。

```sh
uv run ee-power-emi/scripts/norton.py ee-power-emi/assets/norton_mixed.csv \
  --coupled --reference ref --min-spread-uv 2 --max-error-uv 1 \
  --export reports/mixed.csv
uv run ee-power-emi/scripts/choke.py ee-power-emi/assets/choke.json \
  --capture reports/mixed.csv
```

使用与上文相同的每线半和、半差约定。电流正方向为流向负载，导纳矩阵的行对应电流模式，列对应电压模式。

```text
I负载,c = I源,c − Ycc Vc − Ycd Vd
I负载,d = I源,d − Ydc Vc − Ydd Vd
```

例如 Ycd 描述差模电压对共模支路电流的影响，单位 S。它和扼流圈的 Scd21 分别描述噪声源与滤波器，量纲和参考条件不同。导出 CSV 包含 source_y_cc、source_y_cd、source_y_dc、source_y_dd 四组实部和虚部，后缀为 _re、_im。choke.py 读取完整矩阵后优先使用它，转换到两线坐标，再与外部负载和 S4P 联立。需要阻抗矩阵时应对可逆的整个导纳矩阵求逆。

### 怎样选择能区分两种模式的端接

每个频点至少用三种不同的拟合负载，再另留一组验证。对各次测量的 Vc、Vd 分别减去均值，构成 N 行两列的复矩阵。若两列成比例，两个模式即使变化很大也只有一个独立方向，无法辨识全部导纳。

- rank 小于 2 时记录 dependent_modes。满秩时，condition 为最大与最小奇异值之比。
- weakest_spread_uv 是最小奇异值除以 √N 后换算到 µV 的结果。若小于 --min-spread-uv，记录 weak_joint_excitation 并保留该点的缺测状态。用同端接重复测量的波动估计合适门槛。
- [样例表](../assets/norton_mixed.csv)中去掉所有 state 为 skew 的行再运行一次，可以复现下图的三负载对照。2.4 MHz 时加入 82/12 Ω 后，最弱方向离散度从 2.23 提高到 23.84 µV。图中只画了实部，判定同时使用实部和虚部。

![三种端接的响应接近共线，第四种不对称负载使最弱方向的电压变化增大](../assets/norton_mixed.svg)

### 用同一组留出数据比较

[非互易合成源网表](../assets/norton_mixed.cir)在正负线上分别接入 50 Ω 并联 2 nF、100 Ω 并联 1 nF，并用负线电压控制正线的 6 mS 跨导支路。理论 Ycd 和 Ydc 的实部分别为 2 mS 和 8 mS。若误把矩阵转置或强制互易，两个方向就会混淆。电压实部和虚部分别量化到 1 nV。

| MHz | 最弱方向 µV | 独立模态误差 µV | 耦合模型误差 µV |
|---:|---:|---:|---:|
| 0.8 | 29.73 | 3.158 | 0.000736 |
| 1.6 | 26.93 | 5.342 | 0.000599 |
| 2.4 | 23.84 | 7.231 | 0.000925 |

两列误差都取独立 RC 端接的两线较大值。diagonal_worst_uv 仅供对照，退出码按选用模型判断。对照时核对相同的有效频点与验证负载。示例在生成模型和拟合模型一致时接近量化误差，实测应在其他负载和工作点重新验证。

第一条命令三个频点均通过源模型验证。第二条命令的原端接最差点在 0.8 MHz 正线，约 57.00 dBµV，超过示例目标，返回 1。单元测试用同一网表直接接入耦合绕组，逐频核对四个拟合导纳及两线滤后复电压，还覆盖秩不足、最弱方向过小和缺少独立验证组。
