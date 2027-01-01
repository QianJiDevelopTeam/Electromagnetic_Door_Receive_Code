/*********************************************************************************************************************
* STC32G Opensourec Library 即（STC32G 开源库）是一个基于官方 SDK 接口的第三方开源库
* Copyright (c) 2022 SEEKFREE 逐飞科技
*
* 本文件是STC 开源库的一部分
*
* STC32G 开源库 是免费软件
* 您可以根据自由软件基金会发布的 GPL（GNU General Public License，即 GNU通用公共许可证）的条款
* 即 GPL 的第3版（即 GPL3.0）或（您选择的）任何后来的版本，重新发布和/或修改它
*
* 本开源库的发布是希望它能发挥作用，但并未对其作任何的保证
* 甚至没有隐含的适销性或适合特定用途的保证
* 更多细节请参见 GPL
*
* 您应该在收到本开源库的同时收到一份 GPL 的副本
* 如果没有，请参阅<https://www.gnu.org/licenses/>
*
* 额外注明：
* 本开源库使用 GPL3.0 开源许可证协议 以上许可申明为译文版本
* 许可申明英文版在 libraries/doc 文件夹下的 GPL3_permission_statement.txt 文件中
* 许可证副本在 libraries 文件夹下 即该文件夹下的 LICENSE 文件
* 欢迎各位使用并传播本程序 但修改内容时必须保留逐飞科技的版权声明（即本声明）
*
* 文件名称          
* 公司名称          成都逐飞科技有限公司
* 版本信息          查看 libraries/doc 文件夹内 version 文件 版本说明
* 开发环境          MDK FOR C251
* 适用平台          STC32G
* 店铺链接          https://seekfree.taobao.com/
*
* 修改记录
* 日期              作者           备注
* 2024-08-01        大W            first version
* 2026-11-26                       电磁导航 150kHz 双通道采样
********************************************************************************************************************/
/*********************************************************************************************************************
* 接线定义：
*                   ------------------------------------
*                   模块管脚            单片机管脚
*                   详见 em_guide.h 中的接线定义
*                   ------------------------------------
*
* 串口输出：
*                   角度,通道2幅度,通道1幅度
*                   角度单位为度，范围大约 -90~90
********************************************************************************************************************/

#include "zf_common_headfile.h"
#include "em_guide.h"

void main(void)
{
    system_clock = EM_OSC_HZ;                                                   // 外部晶振分支不改 system_clock，波特率按 32MHz 计算
    clock_init(0);                                                              // 使用外部晶振
    debug_init();                                                               // 初始化调试串口 UART1，115200

    gpio_init(EM_LED_PIN, GPO, GPIO_LOW, GPO_PUSH_PULL);                        // 状态灯，采样期间点亮
    em_guide_init();
    mcp6s22_set_gain(4);                                                        // 上电默认 8 倍

    // printf("C251    -- by Dr. ZhuoQing,%s,%s\r\n\r\n", __DATE__, __TIME__);

    while(1)
    {
        gpio_set_level(EM_LED_PIN, GPIO_HIGH);
        em_measure_angle();
        gpio_set_level(EM_LED_PIN, GPIO_LOW);

        printf("%.2f,%.2f,%.2f\r\n", em_angle * 57.29578, em_ch2_value, em_ch1_value);
    }
}
