# 厂商指南与应用边界

核对时记录采用的文档修订、芯片封装、参考板版本及对应图。新版在线文档可能变化。具体器件的参考设计优先于跨系列经验。

| 任务 | 原厂入口与定位 | 在图纸上核对 |
|---|---|---|
| ESP32-S3 裸片 | [Espressif Schematic Checklist，RF Circuit](https://docs.espressif.com/projects/esp-hardware-design-guidelines/en/latest/esp32s3/schematic-checklist.html) | 芯片侧 CLC 兼顾阻抗及谐波，天线侧 CLC 用于调天线，两处之间按 50 Ω 馈线处理。核对两组元件是否各靠近对应端点。 |
| ESP32-S3 四层板 | [Espressif PCB Layout Design，RF 及 Stub 图](https://docs.espressif.com/projects/esp-hardware-design-guidelines/en/latest/esp32s3/pcb-layout-design.html#rf) | 主馈线外层短直、无分支、邻层地连续。图中靠芯片侧电容地端的特定 0201 布置采用二次谐波抑制枝节，建议长 15 mil、100 Ω ±10%，其下 L2 局部挖空并参考 L3。指南说明 0402 及以上无需该枝节。不可把枝节规则延伸到主馈线。 |
| 集成 PCB 天线的 ESP32-S3 模组 | [同指南，Positioning a Module on a Base Board](https://docs.espressif.com/projects/esp-hardware-design-guidelines/en/latest/esp32s3/pcb-layout-design.html) | 按馈点左右方向选图，优先天线伸出底板，馈点靠边。无法伸出时按图切除下方及两侧板材，保留指定区域地铜及接地孔。机壳内各向至少 15 mm 是此处的整机建议，底板开槽按尺寸图另核，不推广到其他模组。 |
| nRF52840 | [Nordic Reference circuitry，PCB guidelines](https://docs.nordicsemi.com/r/bundle/ps_nrf52840/page/ref_circuitry.html) | 参考电路面向 50 Ω 单端天线。多于两层时按原图在匹配电路正下方设置内层禁布以减小寄生电容。定位到相应封装和配置，避免将整个射频区域一律去地。 |
| 天线选择和整机地板 | [TI AN058，§5.1.2 Ground Effects，图 10](https://www.ti.com/lit/an/swra161b/swra161b.pdf) | 比较独立天线板和插入开发板后的方向图。改变地尺寸或形状后重新验证匹配、方向性、效率，不能仅依赖峰值增益。 |
| 校准和调谐 | [TI SWRA726，§4、§5、§7](https://www.ti.com/lit/an/swra726/swra726.pdf) | 先看校准件寄生及校准面，再按频段看 868 MHz 螺旋或 2.4 GHz 倒 F 天线示例。图 7-3 展示只装一颗器件后的中间测量，适合核对圆图移动方向，示例料值不能直接当量产 BOM。 |

**审图示例**。四层板 L2 在匹配区和整条馈线下均被挖空。先通过器件编号辨认厂商定义的局部例外，再按实际截面重算馈线。若是 ESP32-S3 上述参考设计，建议恢复主馈线相邻地，只保留图示局部例外。若仅有顶层截图，先要求补充内层与叠层，标为待核。
