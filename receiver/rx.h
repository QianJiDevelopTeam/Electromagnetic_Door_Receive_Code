#ifndef RECEIVER_H
#define RECEIVER_H

typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned long u32;
#ifdef HOST
#define ROM const
#define XRAM
#else
#define ROM code
#define XRAM xdata
#endif

#define N 256
#define BLOCK 516
#define SINGLE 255
#define INVALID 65535U
typedef struct { float ch1, ch2, angle; } Reading;
extern Reading current;
extern u16 range_value;
extern float omega;
extern u8 packed_mode;

/* Platform interface: DMA stores channels in ascending channel order. */
extern volatile u8 XRAM samples[2*BLOCK];
u8 dma_run(u16 mask);
void gain_init(void);
void set_gain(u8 level);
void tx(u8 c);
void delay_ms(u16 ms);

void make_tables(u8 timing, u8 cfg);
float window_at(u16 i);
u8 capture(u8 first, u8 second);
u8 raw_byte(u16 i);
void dual(Reading *out);
float single(u8 channel);
float ranged(u8 low, u8 high);
u8 choose_gain(float ratio);
void measure(void);
void cycle_measure(void);

void serial_start(void);
void input_byte(u8 c);
void report(void);
#endif
