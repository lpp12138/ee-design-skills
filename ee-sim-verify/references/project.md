# 项目验证计划

把设计阶段、实测和验收依据分开记录。先按产品要求确定判据，再运行计划。保留完整仓库，跨技能脚本按仓库相对位置查找。命令从仓库根目录执行，示例中的超限为预期行为。

```sh
python3 ee-sim-verify/scripts/project.py ee-sim-verify/assets/project.json --out reports/board
```

[示例计划](../assets/project.json) 覆盖电源环路、负载恢复、布线偏差、I²C 上拉、边沿与时钟脉宽、模式转换、SAR 误差、单音频谱和辐射预扫。复制到项目目录后，把 args 里的数据路径改为相对计划所在目录或绝对路径。--out 相对运行命令的当前目录，生成同名前缀的 .md 和 .json。每个文件单独替换，重用前缀会替换旧报告。需要对比版次时使用不同前缀。

## 写一条检查

每条检查用唯一字符串 id。name 为报告标题，evidence 写数据来源、板版次、测量面、工况和仪器或模型版本，source 写规格编号、版本、条款和判据。args 是命令行参数的字符串数组。不要把管道、重定向或程序名写进 args。工具和对应脚本同名。

| tool | 输入与用途 |
| --- | --- |
| check | 首个参数为 spice、rf 或 emi，随后是网表、Touchstone 或已修正 CSV |
| delay、impedance、return_path、stitch | 分层路径 CSV、截面参数 JSON、KiCad 参考铜投影或换层回流过孔检查 |
| i2c | 每线上拉参数 JSON，可附示波器 CSV 和实测供电 |
| loop、rail、pdn、prescan | 环路扫频、示波器波形、PDN 工况或接收机扫频 |
| adc、fft | SAR 参数或单音采样数据 |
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

## 判读与回归

每次按顺序执行所有检查。Markdown 汇总关键测量值，JSON 还含计划参数、各工具原始结果、退出码和异常信息。某条工具运行失败时继续其他检查。汇总退出码按下表从上到下取首个符合项。

| 退出码 | 解释 |
| --- | --- |
| 2 | 计划有误或至少一个检查未正常执行。计划本身无法读取时不生成新报告 |
| 1 | 至少一项超限。若校准表未覆盖其他频点，报告同时注明覆盖不全 |
| 3 | 未见已知超限，仍有未评级或证据不足的项目。检查判据是否齐全、扫频或保持时间是否足够 |
| 0 | 每项都满足已配置的判据 |

未评级包括仅记录基线的 FFT 和匹配候选。证据不足包括采集窗不足、需要的环路交越未出现、EMI 校准不完整，以及受限指标的值为 null。不存在的指标路径表示计划有误。项目报告不改变各工具的模型边界，也不自动证明未采样区间、硬件行为或合规性。
