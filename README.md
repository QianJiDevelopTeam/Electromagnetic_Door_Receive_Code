# Electromagnetic_Door_Receive_Code — STC32G8K64

千骥开发团队（QianJiDevelopTeam）电磁门接收端代码，**STC32G8K64 专用分支**。

本分支基于逐飞 STC32G 开源库 V3.2.4，提供 150 kHz 电磁导航接收固件、已编译 HEX 和配套 Windows 串口上位机。

## 仓库结构

```text
.
├── README.md
├── .gitignore
├── Seekfree_stc32g8k64_electromagnetic_guide_opensource_software/
│   ├── Libraries/                  # 逐飞 STC32G 开源库 V3.2.4
│   └── Project/
│       ├── code/                   # em_guide.c / em_guide.h：ADC DMA、增益切换、相位计算
│       ├── user/                   # main.c / isr.c / isr.h
│       └── mdk/
│           ├── seekfree.uvproj     # Keil C251 工程，目标 STC32G8K64
│           └── out_file/
│               ├── SEEKFREE.hex             # 已校验的最终固件
│               ├── SEEKFREE.map             # 链接内存映射
│               └── build_c251_licensed.log  # 正式许可 C251 编译日志
└── em_serial_host/
    ├── em_serial_monitor.py        # 上位机源码
    ├── serial_protocol.py          # 串口帧解析器
    ├── tests/                      # 自动化测试
    ├── dist/EM_Serial_Monitor.exe  # 免安装 Windows 上位机
    ├── README.md                   # 上位机使用说明
    ├── requirements.txt
    └── build.ps1                   # 重新打包 EXE
```

## 固件功能

- 目标芯片：`STC32G8K64`，Keil 中对应新名称 `AI32G8K64 Series`。
- 导线信号频率：150 kHz。
- 两路直通 ADC 通道：电感 1 → P1.1/ADC1，电感 2 → P1.4/ADC4。
- 两路放大 ADC 通道：电感 1 → P1.0/ADC0，电感 2 → P1.5/ADC5，经 MCP6S22。
- MCP6S22 软件 SPI：CS=P3.2、SI=P3.3、SCK=P1.3。
- 状态灯：P5.4，采样期间点亮。
- 调试串口：UART1，TX=P3.1、RX=P3.0，`115200 8N1`。
- 每帧格式：`角度,通道2幅度,通道1幅度`，角度单位为度，两路幅度为按当前增益折算后的值。

## STC32G8K64 适配内容

原工程目标为 AI32G12K128（原 STC32G12K128），本分支仅针对 8K64 修改必要配置，应用逻辑不变。

| 项目 | 原 AI32G12K128 配置 | 本分支 STC32G8K64 配置 |
|---|---|---|
| 器件 | AI32G12K128 Series | AI32G8K64 Series |
| Flash | 128 KB，`0xFE0000–0xFFFFFF` | 64 KB，`0xFF0000–0xFFFFFF` |
| 内部 EDATA | 4 KB，`0x0000–0x0FFF` | 2 KB，`0x0000–0x07FF` |
| 内部 XDATA | 8 KB，`0x10000–0x11FFF` | 6 KB，`0x10000–0x117FF` |
| 启动 XDATA 清零长度 | `8000H`（32 KB） | `1800H`（6 KB） |
| 栈大小 | `800H`（2048 B） | `7F8H`（2040 B） |

启动代码 `Libraries/zf_common/START251.A51` 中栈区最终位于 `0008H–07FFH`，完全落在 STC32G8K64 的 2 KB EDATA 范围内。

## 编译结果

使用有许可的 Keil C251 V5.60 全量重建：

```text
Program Size: data=8.0 edata+hdata=2040 xdata=4435 const=622 code=19610
L251 RUN COMPLETE.  0 WARNING(S),  0 ERROR(S)
"SEEKFREE" - 0 Error(s), 1 Warning(s).
```

唯一编译警告为库函数 `clock_init` 的 `clock` 参数未使用，不影响功能。

| 资源 | 占用 | STC32G8K64 容量 |
|---|---:|---:|
| 代码 + 常量 | 20,232 字节 | 65,536 字节 Flash |
| XDATA | 4,435 字节 | 6,144 字节，余 1,709 字节 |
| EDATA 栈 | 2,040 字节 | 2,048 字节 EDATA |
| DATA | 8 字节 | 128 字节直接寻址区 |

HEX 已校验：1,279 条 Intel HEX 记录、20,232 字节数据、地址范围 `0xFF0000–0xFF4F87`，所有记录校验和正确。

SHA-256：

```text
D2A8FA12785430C87E15351B1EAE6208EB71FF345878C6008383349FD7FDA468
```

## 上位机

`em_serial_host/dist/EM_Serial_Monitor.exe` 为单文件免安装 Windows 10/11 x64 程序，无需安装 Python。

- 选择 COM 口，默认 `115200 8N1`。
- 实时显示角度、通道 2 幅度、通道 1 幅度。
- 显示最近 10 秒角度及两路幅度曲线。
- 可将接收数据保存为 CSV，包含时间、相对时间和三路数值。
- 接线：USB 转 TTL 的 `RXD → P3.1`，`GND → GND`；如需同时 ISP 下载，转换器 `TXD → P3.0`。
- STC32G8K64 无硬件 USB，接收数据需通过 USB 转串口模块。
- 烧录程序前先关闭上位机，烧录完再打开。

上位机详细说明见 [`em_serial_host/README.md`](em_serial_host/README.md)。

## 重新编译与测试

- 固件：使用 Keil µVision C251 打开 `Seekfree_stc32g8k64_electromagnetic_guide_opensource_software/Project/mdk/seekfree.uvproj`，Rebuild 后生成 `out_file/SEEKFREE.hex`。命令行：

```powershell
UV4.exe -r "Seekfree_stc32g8k64_electromagnetic_guide_opensource_software\Project\mdk\seekfree.uvproj" -o build.log -j0
```

- 上位机：

```powershell
cd em_serial_host
pip install -r requirements.txt
python em_serial_monitor.py
python -m unittest discover -s tests -v
```

上位机 18 项自动化测试及打包后 EXE 的 `--self-test`、`--smoke-test` 均已通过。固件已完成编译和静态内存/HEX 校验，尚未在实体 STC32G8K64 板卡上运行验证。

## 获取分支

```powershell
git clone -b STC32G8K64 https://github.com/QianJiDevelopTeam/Electromagnetic_Door_Receive_Code.git
```
