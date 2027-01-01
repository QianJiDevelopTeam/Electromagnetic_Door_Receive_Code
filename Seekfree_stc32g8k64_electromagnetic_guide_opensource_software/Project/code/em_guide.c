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
* 文件名称          em_guide
* 公司名称          成都逐飞科技有限公司
* 版本信息          查看 libraries/doc 文件夹内 version 文件 版本说明
* 开发环境          MDK FOR C251
* 适用平台          STC32G
* 店铺链接          https://seekfree.taobao.com/
*
* 修改记录
* 日期              作者           备注
* 2026-11-26                       电磁导航 150kHz 双通道采样
********************************************************************************************************************/
/*********************************************************************************************************************
* 接线定义：
*                   ------------------------------------
*                   模块管脚            单片机管脚
*                   LED               P5.4            采样期间点亮
*                   MCP6S22_CS        P3.2            软件 SPI 片选，空闲高
*                   MCP6S22_SI        P3.3            软件 SPI MOSI
*                   MCP6S22_SCK       P1.3            软件 SPI 时钟，空闲低
*                   电感 1 直通       P1.1            ADC 通道 1
*                   电感 2 直通       P1.4            ADC 通道 4
*                   电感 1 放大       P1.0            ADC 通道 0，经 MCP6S22
*                   电感 2 放大       P1.5            ADC 通道 5，经 MCP6S22
*                   UART1_TX          P3.1            调试串口，115200
*                   UART1_RX          P3.0            调试串口
*                   VCC               3.3V电源
*                   GND               电源地
*                   ------------------------------------
********************************************************************************************************************/

#include "zf_common_headfile.h"
#include "zf_driver_soft_spi.h"
#include "em_guide.h"


//===================================================ADC DMA 参数====================================================
#define EM_ADC_DMA_COUNT            (256)                                       // 每个通道的采样点数
#define EM_ADC_DMA_BLOCK            (EM_ADC_DMA_COUNT * 2 + 4)                  // 单通道字节数：256 点 × 2 字节，再加 4 字节硬件平均
#define EM_ADC_DMA_CH_NUM           (2)                                         // 一次 DMA 采集的通道数
#define EM_ADC_DMA_SIZE             (EM_ADC_DMA_BLOCK * EM_ADC_DMA_CH_NUM)      // DMA 缓冲区总长度
#define EM_MCP6S22_CMD_GAIN         (0x40)                                      // MCP6S22 写增益寄存器命令
//===================================================ADC DMA 参数====================================================


//===================================================定义电磁导航全局变量====================================================
float em_angle;                                                                 // 两路相位差，单位弧度
float em_ch1_value;                                                             // 通道 1 折算后的幅度
float em_ch2_value;                                                             // 通道 2 折算后的幅度
//===================================================定义电磁导航全局变量====================================================


static float xdata em_sine[EM_DATA_LENGTH];                                     // 150kHz 正弦参考表
static float xdata em_cosine[EM_DATA_LENGTH];                                   // 150kHz 余弦参考表
static uint8 xdata em_adc_dma_buffer[EM_ADC_DMA_SIZE];                          // ADC DMA 原始数据，必须放在 xdata

static soft_spi_info_struct em_mcp_spi;                                         // MCP6S22 软件 SPI
static float em_omega;                                                          // 每个采样点对应的角增量，单位弧度
static float em_ch1;                                                            // 通道 1 本次相关幅度
static float em_ch2;                                                            // 通道 2 本次相关幅度


//-------------------------------------------------------------------------------------------------------------------
// 函数简介     设置 MCP6S22 增益
// 参数说明     gain            增益档 0~7，对应 1/2/4/5/8/10/16/32
// 返回参数     void
// 使用示例     mcp6s22_set_gain(4);
// 备注信息     软件 SPI 模式 0，先发命令 0x40，再发增益档
//-------------------------------------------------------------------------------------------------------------------
void mcp6s22_set_gain(uint8 gain)
{
    soft_spi_write_8bit_register(&em_mcp_spi, EM_MCP6S22_CMD_GAIN, gain);
}

//-------------------------------------------------------------------------------------------------------------------
// 函数简介     计算采样角频率
// 参数说明     void
// 返回参数     float           每个采样点的角增量，单位弧度
// 使用示例     em_omega = em_sample_omega();
// 备注信息     内部调用
//-------------------------------------------------------------------------------------------------------------------
static float em_sample_omega(void)
{
    uint8 reg;
    uint8 t_setup;
    uint8 t_hold;
    uint8 t_duty;
    uint8 speed;
    uint16 n_clock;
    float f_sample;

    reg = ADCTIM;
    t_setup = reg >> 7;                                                         // ADCTIM.7      建立时间
    t_hold = (reg & 0x60) >> 5;                                                 // ADCTIM[6:5]   保持时间
    t_duty = reg & 0x1f;                                                        // ADCTIM[4:0]   采样脉宽
    speed = ADCCFG & 0x0f;                                                      // ADCCFG[3:0]   ADC 时钟分频

    n_clock = (uint16)(2 * (speed + 1));
    n_clock = (uint16)(n_clock * (t_setup + t_hold + t_duty + 15));

    if(speed == 0)       n_clock += 16;
    else if(speed == 1)  n_clock += 16;
    else if(speed == 2)  n_clock += 18;
    else if(speed == 3)  n_clock += 16;
    else if(speed == 4)  n_clock += 20;
    else if(speed == 5)  n_clock += 24;
    else if(speed == 6)  n_clock += 19;
    else if(speed == 7)  n_clock += 16;
    else if(speed == 8)  n_clock += 18;
    else if(speed == 9)  n_clock += 20;
    else if(speed == 10) n_clock += 22;
    else if(speed == 11) n_clock += 24;
    else if(speed == 12) n_clock += 26;
    else if(speed == 13) n_clock += 28;
    else if(speed == 14) n_clock += 30;
    else                 n_clock += 32;

    f_sample = (float)EM_OSC_HZ;
    f_sample /= n_clock;
    return (float)(2.0 * 3.1415926 * EM_SIGNAL_HZ / f_sample);
}

//-------------------------------------------------------------------------------------------------------------------
// 函数简介     初始化 ADC DMA
// 参数说明     void
// 返回参数     void
// 使用示例     em_adc_dma_init();
// 备注信息     内部调用
//-------------------------------------------------------------------------------------------------------------------
static void em_adc_dma_init(void)
{
    uint16 addr;

    gpio_init(IO_P10, GPI, GPIO_LOW, GPI_IMPEDANCE);                            // ADC0  电感 1 放大
    gpio_init(IO_P11, GPI, GPIO_LOW, GPI_IMPEDANCE);                            // ADC1  电感 1 直通
    gpio_init(IO_P14, GPI, GPIO_LOW, GPI_IMPEDANCE);                            // ADC4  电感 2 直通
    gpio_init(IO_P15, GPI, GPIO_LOW, GPI_IMPEDANCE);                            // ADC5  电感 2 放大

    ADC_CONTR = 0x80;                                                           // 打开 ADC 电源
    ADCCFG = 0x28;                                                              // 右对齐，时钟 18 分频

    DMA_ADC_CFG = 0x0f;
    DMA_ADC_CR = 0x80;                                                          // 使能 ADC DMA
    DMA_ADC_STA = 0;

    addr = (uint16)em_adc_dma_buffer;                                           // xdata 地址的低 16 位
    DMA_ADC_RXAH = (uint8)(addr >> 8);
    DMA_ADC_RXAL = (uint8)addr;

    DMA_ADC_CFG2 = 0x0f;                                                        // 每通道转换 256 次
    DMA_ADC_CHSW0 = 0x00;
    DMA_ADC_CHSW1 = 0x00;
}

//-------------------------------------------------------------------------------------------------------------------
// 函数简介     双通道 ADC DMA 采样
// 参数说明     ch1             ADC 通道号，范围 0~7
// 参数说明     ch2             ADC 通道号，范围 0~7
// 返回参数     void
// 使用示例     em_dma_sample(1, 4);
// 备注信息     内部调用
//-------------------------------------------------------------------------------------------------------------------
static void em_dma_sample(uint8 ch1, uint8 ch2)
{
    DMA_ADC_CHSW0 = (uint8)((1 << ch1) | (1 << ch2));
    DMA_ADC_CHSW1 = 0x00;
    DMA_ADC_STA = 0;
    DMA_ADC_CR = 0xc0;                                                          // 使能并启动
    while(!DMA_ADC_STA)
    {
    }
}

//-------------------------------------------------------------------------------------------------------------------
// 函数简介     读取 DMA 硬件平均值
// 参数说明     block           通道数据块起始下标，取 0 或 EM_ADC_DMA_BLOCK
// 返回参数     float           该通道 256 点的平均值
// 使用示例     average = em_dma_average(0);
// 备注信息     内部调用
//-------------------------------------------------------------------------------------------------------------------
static float em_dma_average(uint16 block)
{
    float average;
    uint16 *word;

    average = em_adc_dma_buffer[block + 513];
    average /= 256.0;
    word = (uint16 *)&em_adc_dma_buffer[block + 514];
    average += *word;
    return average;
}

//-------------------------------------------------------------------------------------------------------------------
// 函数简介     计算两路幅度和相位差
// 参数说明     ch1             输出通道 1 幅度
// 参数说明     ch2             输出通道 2 幅度
// 参数说明     angle           输出相位差，单位弧度，反相时为负
// 返回参数     void
// 使用示例     em_measure_2ch(&em_ch1, &em_ch2, &em_angle);
// 备注信息     内部调用
//-------------------------------------------------------------------------------------------------------------------
static void em_measure_2ch(float *ch1, float *ch2, float *angle)
{
    float sigma_a1;
    float sigma_b1;
    float sigma_a2;
    float sigma_b2;
    float sigma;
    float value1;
    float value2;
    float average1;
    float average2;
    float phase;
    uint16 *sample1;
    uint16 *sample2;
    uint16 i;

    average1 = em_dma_average(0);
    average2 = em_dma_average(EM_ADC_DMA_BLOCK);
    sample1 = (uint16 *)em_adc_dma_buffer;
    sample2 = (uint16 *)&em_adc_dma_buffer[EM_ADC_DMA_BLOCK];

    sigma_a1 = 0;
    sigma_b1 = 0;
    sigma_a2 = 0;
    sigma_b2 = 0;
    sigma = 0;
    for(i = 0; i < EM_DATA_LENGTH; i++)
    {
        value1 = *sample1++;
        value1 -= average1;
        value2 = *sample2++;
        value2 -= average2;
        sigma += value1 * value2;                                               // 两路互积，符号表示同相或反相
        sigma_a1 += value1 * em_sine[i];
        sigma_b1 += value1 * em_cosine[i];
        sigma_a2 += value2 * em_sine[i];
        sigma_b2 += value2 * em_cosine[i];
    }

    *ch1 = sqrt(sigma_a1 * sigma_a1 + sigma_b1 * sigma_b1) / EM_DATA_LENGTH;
    *ch2 = sqrt(sigma_a2 * sigma_a2 + sigma_b2 * sigma_b2) / EM_DATA_LENGTH;
    phase = atan2(*ch1, *ch2);                                                  // 两路幅度都为正，结果在 0~90°
    if(sigma < 0)
    {
        phase = -phase;                                                         // 反相时落到 -90°~0°
    }
    *angle = phase;
}

//-------------------------------------------------------------------------------------------------------------------
// 函数简介     初始化电磁导航
// 参数说明     void
// 返回参数     void
// 使用示例     em_guide_init();
// 备注信息     初始化 MCP6S22、ADC DMA，并生成 150kHz 正弦余弦参考表
//-------------------------------------------------------------------------------------------------------------------
void em_guide_init(void)
{
    uint16 i;
    float phase;

    soft_spi_init(&em_mcp_spi, 0, 0,                                            // SPI 模式 0，无额外延时
                  EM_MCP6S22_SCK_PIN,
                  EM_MCP6S22_MOSI_PIN,
                  SOFT_SPI_PIN_NULL,
                  EM_MCP6S22_CS_PIN);

    em_adc_dma_init();
    em_omega = em_sample_omega();

    for(i = 0; i < EM_DATA_LENGTH; i++)
    {
        phase = i * em_omega;
        em_sine[i] = sin(phase);
        em_cosine[i] = cos(phase);
    }

    em_ch1 = 0;
    em_ch2 = 0;
    em_angle = 0;
    em_ch1_value = 0;
    em_ch2_value = 0;
}

//-------------------------------------------------------------------------------------------------------------------
// 函数简介     测量两路相位差
// 参数说明     void
// 返回参数     void
// 使用示例     em_measure_angle();
// 备注信息     相位差写入 em_angle，幅度写入 em_ch1_value、em_ch2_value
//-------------------------------------------------------------------------------------------------------------------
void em_measure_angle(void)
{
    float f_max;
    float f_gain;
    uint16 scale;

    em_dma_sample(1, 4);                                                        // 直通：通道 1、通道 4
    em_measure_2ch(&em_ch1, &em_ch2, &em_angle);

    f_max = (em_ch1 > em_ch2) ? em_ch1 : em_ch2;
    f_gain = 1000.0 / f_max;

    if(f_gain < 11)
    {
        scale = 32 * 11;
    }
    else if(f_gain >= 10.0 && f_gain < 22.0)
    {
        mcp6s22_set_gain(0);                                                    // 1 倍
        scale = 32;
    }
    else if(f_gain >= 22.0 && f_gain < 44.0)
    {
        mcp6s22_set_gain(1);                                                    // 2 倍
        scale = 16;
    }
    else if(f_gain >= 44.0 && f_gain < 55.0)
    {
        mcp6s22_set_gain(2);                                                    // 4 倍
        scale = 10;
    }
    else if(f_gain >= 55.0 && f_gain < 88.0)
    {
        mcp6s22_set_gain(3);                                                    // 5 倍
        scale = 8;
    }
    else if(f_gain >= 88.0 && f_gain < 110.0)
    {
        mcp6s22_set_gain(4);                                                    // 8 倍
        scale = 5;
    }
    else if(f_gain >= 110.0 && f_gain < 176.0)
    {
        mcp6s22_set_gain(5);                                                    // 10 倍
        scale = 4;
    }
    else if(f_gain >= 176.0 && f_gain < 352.0)
    {
        mcp6s22_set_gain(6);                                                    // 16 倍
        scale = 2;
    }
    else
    {
        mcp6s22_set_gain(7);                                                    // 32 倍
        scale = 1;
    }

    if(11 <= f_gain)
    {
        em_dma_sample(0, 5);                                                    // 放大后：通道 0、通道 5
        em_measure_2ch(&em_ch1, &em_ch2, &em_angle);
    }

    em_ch1_value = em_ch1 * scale;
    em_ch2_value = em_ch2 * scale;
}
