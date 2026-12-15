# 动态串扰如何改变接收端过阈时刻

## 分开检查毛刺与延迟

按 [Cadence 的串扰分析说明](https://community.cadence.com/cadence_blogs_8/b/di/posts/glitch-noise-analysis-and-fixing-with-tempus)，受扰线保持高、低电平时检查[静态噪声裕量](receiver_margin.md)，受扰线也在翻转时检查边沿偏移。先让干扰线保持静止并保留端接，记录受扰线在接收引脚跨过指定阈值的时刻。再开启干扰线，按同一阈值和相同边沿方向配对。

```text
Δt = 有干扰时的过阈时刻 − 基线过阈时刻
```

正值表示推迟（push-out），负值表示提前（pull-in）。若采样时钟固定，数据晚到会压缩建立裕量，下一数据边沿早到会压缩保持裕量。时钟也受扰时需比较两者的相对偏移。

## 扫描边沿相位并实测复核

[Cadence 的时序示例](https://community.cadence.com/cadence_blogs_8/b/breakfast-bytes/posts/handling-variability-in-the-modern-design-cycle)指出，同向翻转可能加快边沿，反向翻转可能减慢边沿。板上还要考虑传播时延和反射。扫描实际可出现的相对相位，对上升沿、下降沿分别记录最大提前量和推迟量，在极值附近加密采样。若出现多次过阈或漏边沿，保留波形单独排查。

按 [Keysight 测试指南第 7 页](https://www.keysight.com/nl/en/assets/7018-05087/data-sheets-archived/5992-1308.pdf#page=7)同步采集两线，校正通道时差。复测时固定探头位置、触发基准和带宽，比较干扰开关前后的结果。

## 复现两条线同时翻转

在仓库根目录运行。示例的提前和推迟预算均为 5 ps，两个方向均有超限，预期返回 1。

```sh
uv run ee-rf/scripts/xtiming.py ee-rf/assets/xtiming.json --csv reports/phase.csv
```

[配置](../assets/xtiming.json)中的 network 相对配置文件解析。ports 按干扰源、干扰线负载、受扰线驱动、受扰线接收的顺序填写单端 S4P 端口号。改变传播方向时同步调整 ohm 和 pf，它们分别指定各端的电阻与并联电容。此处端口 3 是受扰线驱动器，端口 4 是观察点。

- 两个激励分别设置开路摆幅 volts、0 到 100% 的线性上升和下降时间 rise_ps 及半幅占空比 duty。两线周期相同，受扰源从 0 ps 开始上升。phase_ps 为干扰源开始上升的相对延时。phase_steps 等分一个周期，不重复终点。
- 先将干扰源电压设为零并保留其阻抗，计算受扰线到达 threshold_mv 的基线。再保持四端负载不变，把干扰源到接收端的复响应逐次谐波乘以 exp(−j2πfΔt)，和基线叠加后变换回时域。两条传输路径都计入负载反射。
- 一个周期内按相邻样本线性插值求过阈时间，包括最后一点到下一周期首点。对同方向边沿取最短有符号时间差，前提是实际偏移小于半周期。若基线或合成波形没有唯一的一升一降，或边沿相差恰好半周期，该相位进入 ambiguous_ps，逐相位结果保留全部过阈时刻。
- 设提前预算 A、推迟预算 D，单边沿剩余裕量为 min(A + Δt, D − Δt)。earliest 和 latest 分别给出最小与最大偏移，worst 按剩余裕量选择。violations 统计超限边沿数，一个相位可有两个超限边沿。
- 配置中的 max_delta_ps 控制带宽敏感度。输出同名字段是保留全部谐波与只保留低半带谐波时所得偏移的最大差值。若超过门槛，或存在无法配对的边沿，incomplete 为真。已知超限返回 1，仅证据不足返回 3，全部采样满足返回 0，输入错误返回 2。

![受扰线上升沿的时刻偏移随干扰源延时改变，浅绿色区域为 ±5 ps 预算](../assets/xtiming.svg)

## 核对带宽、相位分辨率与瞬态模型

示例周期为 4 ns，判定阈值 600 mV。只检查两线同时起跳时，上升沿推迟约 2.11 ps，容易漏掉附近的最差相位。下表在同一偶模与奇模模型上比较两种数值设置，括号为干扰源延时。

| 扫频上限与相位步进 | 上升沿最大提前 | 上升沿最大推迟 | 下降沿最大提前 | 下降沿最大推迟 |
|---|---:|---:|---:|---:|
| 5 GHz、50 ps | 10.11 ps（2250 ps） | 9.92 ps（250 ps） | 10.12 ps（2250 ps） | 9.97 ps（250 ps） |
| 50 GHz、10 ps | 10.21 ps（2270 ps） | 10.23 ps（290 ps） | 10.20 ps（2260 ps） | 10.22 ps（280 ps） |

可按以下命令复现第二行。实际收敛检查应先固定频带增加相位点数，再固定相位步进提高带宽，以区分两种影响。

```sh
mkdir -p reports
python3 ee-rf/scripts/modal_line.py --even 55 80 --odd 45 76 \
  --steps 200 --stop-hz 50e9 > reports/wide.s4p
python3 - <<'PY'
import json
from pathlib import Path
cfg = json.loads(Path("ee-rf/assets/xtiming.json").read_text())
cfg.update(network="wide.s4p", phase_steps=400)
Path("reports/wide.json").write_text(json.dumps(cfg))
PY
uv run ee-rf/scripts/xtiming.py reports/wide.json --csv reports/phase-wide.csv
```

[ngspice 网表](../assets/xtiming.cir)在相同的耦合线上直接施加两路脉冲，分别测量干扰源静止、延时 290 ps 和延时 2270 ps 的第五周期。执行 `python3 -m unittest discover -s ee-rf -p test_xtiming.py` 可复核六个过阈时间，允许数值差 0.02 ps。该门槛仅用于合成电路的一致性测试。实测还要核对驱动非线性、封装、采样参考、接收器迟滞和测量不确定度。异步突发数据、不同频率以及多干扰源应另做时域验证。

有发端和收端同步波形时，按 [示波器串扰时序](xtscope.md) 对照相同相位的预测和采集结果。
