# AI8051U 电磁门接收端重建版（未验证）

> [!WARNING]
> **未验证：尚未进行实板测试。** PC 模拟不能确认 ADC 采样时序、相位方向、增益切换或串口输出在实板上是否正确。

千机开发团队 · `AI8051U_rebuild` 分支。基于 V2.1 固件行为重写，适用于 40 MHz 的 AI8051U，接收 150 kHz 双通道电磁导航信号，不含 OLED 功能。此工程不是原作者源码。

- [工程使用说明](receiver/README.md)：引脚、串口协议、构建步骤与验证范围。
- [Keil C251 工程](receiver/Receiver.uvproj)：使用 C251 工具链编译，不适用普通 C51。
- [PC 模拟器构建脚本](receiver/build_pc.cmd)：在 Windows 上使用 GCC 或 Zig 编译并运行回归测试。

```powershell
git clone -b AI8051U_rebuild https://github.com/QianJiDevelopTeam/Electromagnetic_Door_Receive_Code.git
```
