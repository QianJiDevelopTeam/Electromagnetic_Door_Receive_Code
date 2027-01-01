# Electromagnetic_Door_Receive_Code

电磁门接收端代码仓库，由千骥开发团队（QianJiDevelopTeam）维护。

本仓库按单片机型号建立分支，`main` 仅作为分支索引，不直接存放某一型号的完整固件。

## 分支说明

| 分支 | 用途 |
|---|---|
| `main` | 仓库说明与分支索引 |
| `STC32G8K64` | STC32G8K64（Keil 新名称 AI32G8K64）专用电磁导航接收固件、构建产物和配套串口上位机 |

## 获取指定分支

```powershell
git clone -b STC32G8K64 https://github.com/QianJiDevelopTeam/Electromagnetic_Door_Receive_Code.git
```

## 分支内容概览

`STC32G8K64` 分支包含：

- `Seekfree_stc32g8k64_electromagnetic_guide_opensource_software/`
  - 基于逐飞 STC32G 开源库 V3.2.4 的 150 kHz 电磁导航接收固件。
  - UART1 输出格式：`角度,通道2幅度,通道1幅度`。
  - 已按 STC32G8K64 的 64 KB Flash、2 KB EDATA、6 KB XDATA 调整器件配置和启动代码。
  - 已使用有许可的 Keil C251 V5.60 完成编译与 HEX 校验。
- `em_serial_host/`
  - Windows 串口监测上位机源码、测试、使用说明和免安装 EXE。
  - 支持实时显示角度/两路幅度、最近 10 秒曲线和 CSV 记录。

详细参数、接线、编译结果和使用方法见 `STC32G8K64` 分支根目录的 `README.md`。
