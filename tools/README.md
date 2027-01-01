# 在本地验证仓库

从仓库根目录运行。所有命令都只在本机或指定的本地虚拟机中执行，不会提交、推送或启动 GitHub Actions。首次运行 uv 可能需要联网下载 Python 包。

| 命令 | 执行范围 |
| --- | --- |
| `make test` | Python 回归、ngspice 电路和项目报告。需要 Python 3、uv、ngspice |
| `python3 tools/kicad_check.py` | 使用 KiCad CLI 和 uv 做原生 DRC、重铺与求解复核 |
| `python3 tools/openems_check.py` | 使用 octave-cli、CSXCAD、openEMS 和 uv 运行双网格电磁仿真 |
| `make verify` | 顺序执行以上各组。设置 VERIFY_LIMA 时增加 Linux 回归，并把电磁仿真放在本机虚拟机中执行 |

## 一次运行并保存结果

```sh
make verify > /tmp/ee-verify.json
```

进度与回归日志写入标准错误。JSON 的 checks 分组记录结果，status 为 passed、failed 或 missing。任一组失败时总状态为 failed，其次为 missing，只有全部通过才返回 passed。某组失败或缺少工具时仍尝试其他组。需要精确区分退出码时直接运行 `python3 -B tools/local_check.py`，0 表示通过，1 表示失败，3 表示缺少工具。make 会将非零状态汇总为自身的错误码。

### 加快本地迭代

默认每次只运行一组。可按机器的 CPU 和内存调整并发组数。每组仍用独立解释器，并行时各组完成后整段打印日志，JSON 始终按选定顺序排列。

```sh
TEST_JOBS=3 make test
python3 -B tools/regression.py --jobs 2 --suite ee-rf --suite ee-power-emi
TEST_JOBS=3 VERIFY_LIMA=field make verify > /tmp/ee-verify.json
```

`--jobs` 优先于环境变量 `TEST_JOBS`，两者均要求正整数。重复传入 `--suite` 可选择多组，组名见 `--help`。选跑结果仅覆盖指定组。完整验证会将并发设置传给主机和 Lima 客户机，KiCad 与 openEMS 仍按原顺序执行。

### 看懂每组回归结果

只跑基础回归时可用 `make test > /tmp/ee-tests.json`。工程样例、验证工具和各技能使用独立 Python 进程。某组失败或找不到测试时会记录失败，继续执行其余组。控制台保留 traceback。完整验证的 checks.host 和可选的 checks.linux 使用同一份报告格式。

| 字段 | 含义 |
| --- | --- |
| tests、skipped | unittest 计入的测试总数和跳过的条目数。测试总数包括失败与跳过项 |
| jobs、wall_seconds | 并发上限（最多为选中的组数）和整轮回归的实际耗时秒数。并行时各组耗时有重叠 |
| failed_suites | 未通过的测试组名，空列表表示各组均成功 |
| suites | 以测试组名索引，记录状态、耗时秒数和该组测试数 |
| failures、errors | 断言失败、测试执行异常的用例 ID |
| expected_failures、unexpected_successes | 预期失败和意外成功的用例 ID |
| 组内 skipped | 跳过的用例 ID 与原因 |

从保存的完整报告定位问题。只在本机运行时不会出现 linux 组。

```sh
python3 - /tmp/ee-verify.json <<'PY'
import json, sys
with open(sys.argv[1]) as stream:
    checks = json.load(stream)["checks"]
for name, result in checks.items():
    print(name, result["status"])
    for suite, row in result.get("suites", {}).items():
        print(" ", suite, row["tests"], "tests", row["seconds"], "s")
        if row["status"] != "passed" or row["skipped"]:
            print(row)
PY
```

### KiCad

推荐使用带 `pcb drc --refill-zones --save-board` 的 KiCad 10。kicad-cli 不在 PATH 时，用 KICAD_CLI 指定其绝对路径。脚本只将待处理的测试板放入临时目录，并链接仓库的 Fixture.pretty 与 fp-lib-table。即使 DRC 生成项目状态文件，也不会写回源板目录。

检查 pair 的 DRC，比较 placement 在 KiCad 重存前后的两段走线延时、焊盘邻近区间与 ngspice 结果（需要 ngspice），复核 split 与 split-segmented 的缺口、绕行和压降、vias 的换层回流和过孔邻近长度、crosstalk 的连续并行长度、净距和 ngspice 近端与远端串扰峰值、coupled-route 的电阻位置、耦合区截断、接收端延时、受扰焊盘串扰与重存前后仿真一致性、crosstalk-multi 的受扰线并集长度及多网并行区间、crosstalk-angle 的近似平行区间、邻网重叠长度和包含圆头的全角度邻近长度、stubs 的孔壁残桩和陷波角点、supply 的多负载压降及 bridge 的过孔分流。示例中的设计超限属于预期结果，脚本同时核对工具退出码和数值范围。

split-segmented 从 split 临时生成，将 DP 在缺口内的 (15, 10) mm 处拆成两段并反转第二段。两块板分别经过重铺、保存和 DRC，再用各自的 DRC JSON 检查参考面。期望两者都得到一个 2 mm 缺口、8 mm 同层几何路径、6 mm 绕行增量，DM 全程覆盖。结果中的 fragments 应分别为 1 和 2，可据此识别分段信息丢失。

### 本机 Linux 或本地虚拟机

Debian 12 的 octave-openems 包提供示例所需的 Octave 接口。检查 `octave-cli -qfH --eval 'pkg load csxcad; pkg load openems;'` 和 `openEMS` 是否可用。验证会运行 4 mm、3 mm 两个网格，检查谐振偏移、方向图积分、效率和 scikit-rf 回读。另运行[屏蔽残桩算例](../ee-pcb-layout/references/stubs.md#用三维场求解检查理想公式)的五组双向扫描，每组分别激励两端，用 scikit-rf 从五个 S2P 文件回读 6420 个复数并逐项对照 CSV，核对直通、功率和、网格频移及短残桩趋势。细网格两处陷波分别应落在 21.75 和 25.15 GHz 的 ±0.5 GHz 范围。五个 S2P 还需通过相干功率比 ≤ 1.02、无损谱范数误差 ≤ 0.02、复数互易误差 ≤ 0.01 的算例检查。仿真输出位于临时目录。

如果 macOS 上没有 Octave 接口，可以使用一台已运行的本地 Lima Linux 实例。将**当前仓库**只读挂载到虚拟机 /repo。请先确认来宾系统的 PATH 中有 make、python3、uv、ngspice、octave-cli 和 openEMS。主机仍需 make test 的工具及 KiCad。

```sh
limactl shell --workdir /repo field -- ls tools
VERIFY_LIMA=field make verify > /tmp/ee-verify.json
```

将 field 换成实际实例名。脚本不会自动创建、启动、关闭或修改虚拟机。主机和来宾读取同一份代码。来宾的 uv 缓存位于其本地环境。make clean 只清理仓库内生成的 Python 缓存。

这组检查复现仓库示例的主要工程判据。工具版本、架构与操作系统可能不同，结果不等同于远端运行记录，也不能证明目标板的实测表现。
