#include "rx.h"
#include <math.h>

/* The target reserves 0x10000..0x11007 outside the linker allocation pool. */
#ifdef HOST
static float cosine[N], triangle[N], sine[N];
volatile u8 samples[2*BLOCK];
#else
static float xdata cosine[N] _at_ 0x0000;
static float xdata triangle[N] _at_ 0x0400;
static float xdata sine[N] _at_ 0x0800;
volatile u8 xdata samples[2*BLOCK] _at_ 0x0c00;
#endif
static u8 ROM compensation[16] = {16,16,18,16,20,24,19,16,18,20,22,24,26,28,30,32};
static u16 first_offset;
static u8 channels;
static u8 measured;
Reading current;
u16 range_value;
float omega;

void make_tables(u8 timing, u8 cfg)
{
    u16 i, cycles;
    float phase;
    cfg &= 15;
    cycles = ((timing >> 7) + ((timing >> 5) & 3) + (timing & 31) + 15)
             * 2 * (cfg + 1) + compensation[cfg];
    omega = 942477.75f / (40000000.0f / cycles);
    for (i=0; i<N; ++i) {
        phase = i * omega;
        sine[i] = (float)sin(phase);
        cosine[i] = (float)cos(phase);
        triangle[i] = (i <= 128 ? i : N-i) / 128.0f;
    }
    measured = channels = 0;
    /* A single-channel dump includes the previous block 1. Start it clean. */
    for (i=BLOCK; i<2*BLOCK; ++i) samples[i]=0;
    current.ch1 = current.ch2 = current.angle = 0;
    range_value = INVALID;
}

float window_at(u16 i) { return triangle[i]; }

u8 capture(u8 first, u8 second)
{
    u16 mask;
    channels = 0;
    if (first > 15 || first == second || (second != SINGLE && second > 15)) return 0;
    mask = 1U << first;
    if (second != SINGLE) mask |= 1U << second;
    first_offset = second < first ? BLOCK : 0;
    samples[512] = samples[BLOCK+512] = 0xff;
    if (!dma_run(mask) || samples[first_offset+512] != first) return 0;
    if (second != SINGLE && samples[BLOCK-first_offset+512] != second) return 0;
    channels = second == SINGLE ? 1 : 2;
    return channels;
}

u8 raw_byte(u16 i)
{
    return samples[i < BLOCK ? first_offset+i : i-first_offset];
}

/* 1CD9: first byte goes into R4 (high), second into R7 (low). */
static u16 word_at(u16 off)
{
    return ((u16)samples[off] << 8) | samples[off+1];
}

static float baseline(u16 off)
{
    /* STC example 60: channel, remainder, average (big-endian u16). */
    return word_at(off+514) + samples[off+513] / 256.0f;
}

static float magnitude(float s, float c)
{
    return (float)sqrt(s*s + c*c) / N;
}

/* 05D5 reads only the two oscillators. The window is used by 1065. */
void dual(Reading *out)
{
    u16 i, a=first_offset, b=BLOCK-a;
    float x,y,dc1,dc2,s1=0,c1=0,s2=0,c2=0,dot=0;
    out->ch1 = out->ch2 = out->angle = 0;
    if (channels != 2) return;
    dc1 = baseline(a);
    dc2 = baseline(b);
    for (i=0; i<N; ++i) {
        x = word_at(a+2*i) - dc1;
        y = word_at(b+2*i) - dc2;
        dot += x*y;
        s1 += x*sine[i]; c1 += x*cosine[i];
        s2 += y*sine[i]; c2 += y*cosine[i];
    }
    out->ch1 = magnitude(s1,c1);
    out->ch2 = magnitude(s2,c2);
    if (out->ch1 || out->ch2) out->angle = (float)atan2(out->ch1,out->ch2);
    if (dot < 0) out->angle = -out->angle;
}

float single(u8 channel)
{
    u16 i;
    float dc,x,s=0,c=0;
    if (!capture(channel,SINGLE)) return 0;
    dc = baseline(0);
    for (i=0; i<N; ++i) {
        x = (word_at(2*i)-dc)*triangle[i];
        s += x*sine[i]; c += x*cosine[i];
    }
    return magnitude(s,c);
}

float ranged(u8 low, u8 high)
{
    float direct, g1, g7;
    direct = single(low);
    set_gain(1); g1 = single(high);
    set_gain(7); g7 = single(high);
    if (g7 < 500) return g7/352.0f;
    return g1 < 500 ? g1/22.0f : direct;
}

u8 choose_gain(float ratio)
{
    static u16 ROM limit[7] = {11,44,55,88,110,176,352};
    u8 g=0;
    while (g<7 && ratio>=limit[g]) ++g;
    return g;
}

void measure(void)
{
    float peak,ratio;
    u8 g;
    measured=1;
    if (capture(10,1)) {
        dual(&current);
        peak = current.ch1 > current.ch2 ? current.ch1 : current.ch2;
        if (peak < 1) { range_value = 999; return; }
        /* 0BFx: DR4=1000, DR0=peak; DR28 keeps the unrounded ratio. */
        ratio = 1000.0f/peak;
        range_value = ratio >= 999 ? 998 : (u16)ratio;
        g = choose_gain(ratio);
        if (!g) return; /* 0C25 jumps directly to RET. */
        set_gain(g);
        if (capture(11,5)) { dual(&current); return; }
    }
    current.ch1 = current.ch2 = current.angle = 0;
    range_value = INVALID;
}

/* 0848: a/angle already acquired a reading, so report it once before resampling. */
void cycle_measure(void)
{
    if (!measured) measure();
    measured=0;
}
