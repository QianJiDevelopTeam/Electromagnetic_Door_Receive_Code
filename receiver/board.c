/* AI8051U, Keil C251 source mode. Only registers used by this board. */
#include "rx.h"

sfr PCON=0x87;
sfr TMOD=0x89;
sfr TL0=0x8a;
sfr TL1=0x8b;
sfr TH0=0x8c;
sfr TH1=0x8d;
sfr AUXR=0x8e;
sfr P1M1=0x91;
sfr P1M0=0x92;
sfr P0M1=0x93;
sfr P0M0=0x94;
sfr SCON=0x98;
sfr SBUF=0x99;
sfr P_SW1=0xa2;
sfr P3M1=0xb1;
sfr P3M0=0xb2;
sfr P4M1=0xb3;
sfr P4M0=0xb4;
sfr P_SW2=0xba;
sfr ADC_CONTR=0xbc;
sfr P5M1=0xc9;
sfr P5M0=0xca;
sfr ADCCFG=0xde;
sfr WTST=0xe9;
sfr CKCON=0xea;
sfr USBCON=0xf4;
sbit EA=0xaf;
sbit ES=0xac;
sbit ET0=0xa9;
sbit ET1=0xab;
sbit TR0=0x8c;
sbit TF0=0x8d;
sbit TR1=0x8e;
sbit TF1=0x8f;
sbit RI=0x98;
sbit TI=0x99;
sbit TXD1=0xb1;
sbit VALID_LED=0x96;
sbit PROBE=0xc8;
sbit LATCH=0xc0;
sbit SDI=0xc2;
sbit SCLK=0xc3;

#define XS(addr) (*(volatile u8 far *)(0x7e0000UL+(addr)))
#define DMA_CR XS(0xfa11)
#define DMA_STA XS(0xfa12)
#define DMA_ADC_CFG2 XS(0xfa19)
#define DMA_ADC_AMTH XS(0xfa82)
#define ADCTIM XS(0xfea8)

static volatile u32 ticks;
static volatile u8 xdata ring[32] _at_ 0x10f1;
static volatile u8 head,tail,tx_done;

void timer0_isr(void) interrupt 1 using 2
{
    ++ticks;
}

void uart_isr(void) interrupt 4 using 1
{
    u8 c,next;
    if (RI) {
        c=SBUF; RI=0;
        next=(head+1)&31;
        if (next!=tail) { ring[head]=c; head=next; }
    }
    if (TI) { TI=0; tx_done=1; }
}

static u32 now(void)
{
    u32 t;
    u8 enabled=EA;
    EA=0; t=ticks; EA=enabled;
    return t;
}

void delay_ms(u16 ms)
{
    u32 start=now();
    while (now()-start < ms) { }
}

void tx(u8 c)
{
    u32 start=now();
    tx_done=0; TI=0; SBUF=c;
    while (!tx_done && now()-start<3) { }
}

static void shift_byte(u8 v)
{
    u8 mask;
    for (mask=128; mask; mask>>=1) {
        SDI=(v&mask)!=0;
        SCLK=1; SCLK=0;
    }
}

void set_gain(u8 level)
{
    LATCH=0;
    shift_byte(0x40); shift_byte(level>7 ? 7 : level);
    LATCH=1;
}

static void adc_init(void)
{
    /* ADC1/5 on P1.1/5, ADC10/11 on P0.2/3: high impedance. */
    P1M0 &= 0xdd; P1M1 |= 0x22;
    XS(0xfe11) &= 0xdd; XS(0xfe41) &= 0xdd; XS(0xfe31) &= 0xdd;
    P0M0 &= 0xf3; P0M1 |= 0x0c;
    XS(0xfe10) &= 0xf3; XS(0xfe40) &= 0xf3; XS(0xfe30) &= 0xf3;
    ADC_CONTR=0x80; ADCCFG=0x28; delay_ms(2);
    XS(0xfa10)=15; DMA_CR=0x80; DMA_STA=0;
    XS(0xfa17)=0x0c; XS(0xfa18)=0; /* DMA offset 0x0c00 */
    DMA_ADC_AMTH=0; XS(0xfa13)=0; /* one sweep */
    DMA_ADC_CFG2=15; /* 256 conversions per selected ADC channel */
    XS(0xfa1e)=0; XS(0xfa1f)=0;
}

u8 dma_run(u16 mask)
{
    u32 start;
    XS(0xfa1a)=(u8)mask; XS(0xfa1b)=(u8)(mask>>8);
    DMA_STA=0; DMA_CR=0xc0;
    start=now();
    while (!(DMA_STA&1)) {
        if (now()-start>=20) { DMA_CR=0; DMA_STA=0; return 0; }
    }
    DMA_STA=0;
    return 1;
}

static void board_init(void)
{
    u16 wait=60000U;
    EA=0; P_SW2 |= 0x80; WTST=0; CKCON=0;
    PROBE=1; P5M1 &= 0xfe; P5M0 |= 1;
    VALID_LED=0; P1M1 &= 0xbf; P1M0 |= 0x40;
    XS(0xfe03)=0xc0;
    while (!(XS(0xfe03)&1)) { if (!--wait) for (;;) { } }
    XS(0xfe01)=0; XS(0xfe00)=1; USBCON=0;
    ticks=0; head=tail=tx_done=0;
    TR1=0; ET1=0; TR0=0; PCON &= 0x7f;
    /* Both timers in 1T, mode 0 (16-bit reload); UART1 uses T1. */
    AUXR=(AUXR&0xfe)|0xc0; TMOD=0; XS(0xfea1)=0;
    TL1=0xa9; TH1=0xff; TF1=0;
    P_SW1 &= 0x3f; P3M0 &= 0xfe; P3M1 |= 1;
    TXD1=1; P3M1 &= 0xfd; P3M0 |= 2;
    SCON=0x50; ES=1; TR1=1;
    TH0=0x63; TL0=0xc0; TF0=0; ET0=1; TR0=1; EA=1;
    adc_init();
    make_tables(ADCTIM,ADCCFG);
}

void gain_init(void)
{
    LATCH=1; SDI=0; SCLK=0;
    P4M1 &= 0xf2; P4M0 |= 0x0d;
}

void main(void)
{
    u8 c;
    board_init();
    serial_start();
    for (;;) {
        PROBE=0; cycle_measure(); PROBE=1;
        VALID_LED=(range_value!=999 && range_value!=INVALID);
        report();
        /* 1DE0 consumes at most one character after each report. */
        if (tail!=head) {
            c=ring[tail]; tail=(tail+1)&31;
            input_byte(c);
        }
    }
}
