#include "rx.h"
#include <string.h>

u8 packed_mode;
#ifdef HOST
static char line[120], tokens[5][16], quoted_text[32];
#else
static char xdata tokens[5][16] _at_ 0x1008;
static char xdata line[120] _at_ 0x1058;
static char xdata quoted_text[32] _at_ 0x10d0;
#endif
static u8 used;
static Reading debug_reading;

static void text(const char *p)
{
    while (*p) tx((u8)*p++);
}

static void newline(void) { text("\r\n"); }

static void number(u32 n, u8 width, char pad)
{
    char reverse[10];
    u8 count=0;
    do {
        reverse[count++] = (char)('0'+n%10);
        n /= 10;
    } while (n);
    while (width>count) { tx(pad); --width; }
    while (count) tx(reverse[--count]);
}

static void decimal(float value, u8 places)
{
    u32 whole, frac, scale = places == 4 ? 10000UL : 1000000UL;
    if (value<0) { tx('-'); value = -value; }
    whole = (u32)value;
    frac = (u32)((value-whole)*scale + 0.5f);
    if (frac>=scale) { ++whole; frac=0; }
    number(whole,0,' '); tx('.'); number(frac,places,'0');
}

static void field(float value) { decimal(value,6); tx(' '); }

void serial_start(void)
{
    used=0;
    packed_mode=1;
    text("C251    -- by Dr. ZhuoQing,Dec 29 2026,14:35:54\r\n\r\n");
    gain_init(); set_gain(4);
    text("Data Sample Omega:"); decimal(omega,6); newline();
}

static void header(u8 kind) { tx(0xaa); tx(0x55); tx(kind); }

void report(void)
{
    if (packed_mode) header(0x11); else text("A5");
    if (range_value==INVALID) { text("EEE\r\n"); return; }
    if (!packed_mode && current.angle>0) tx('+');
    decimal(current.angle,4); newline();
    if (packed_mode) {
        delay_ms(1);
        header(0x22); number(range_value,3,' '); newline();
    }
}

static u8 split(void)
{
    u8 i=0,argc=0,len;
    while (argc<5) {
        while (line[i]==' ') ++i;
        if (!line[i]) break;
        len=0;
        /* 0D18 stores quoted text separately, NOT as an argument. */
        if (line[i]=='\'') {
            ++i;
            while (line[i] && line[i]!='\'') {
                if (len<31) quoted_text[len++]=line[i];
                ++i;
            }
            quoted_text[len]=0;
            if (line[i]) ++i;
            continue;
        }
        while (line[i] && line[i]!=' ') {
            if (len<15) tokens[argc][len++] = line[i];
            ++i;
        }
        tokens[argc++][len]=0;
    }
    return argc;
}

static void gain_command(u8 argc)
{
    const char *p=tokens[1];
    u8 g=0,negative;
    if (argc<2) goto usage;
    while (*p=='\t') ++p;
    negative=(*p=='-');
    if (*p=='+' || negative) ++p;
    if (*p<'0' || *p>'9') goto usage;
    while (*p>='0' && *p<='9') {
        if (*p>'7' || g) goto usage;
        g=(u8)(*p++-'0');
    }
    if (negative && g) goto usage;
    set_gain(g); text("Set Gain:"); number(g,0,' '); newline();
    return;
usage:
    text("Usage: gain 0..7\r\n");
}

static void dump(u8 pair)
{
    static char ROM hex[]="0123456789abcdef";
    u16 i;
    u8 v;
    if (!capture(pair?11:10,pair?5:SINGLE)) return;
    /* Both loops compare with 0408h; adc leaves the old second block intact. */
    for (i=0; i<2*BLOCK; ++i) {
        v = raw_byte(i);
        tx(hex[v>>4]); tx(hex[v&15]); tx(' ');
        if (i%48==47) newline();
    }
    newline();
}

#define IS(name) (strcmp(tokens[0],name)==0)
static void execute(void)
{
    u8 argc=split();
    u16 i;
    if (!argc) return;
    if (IS("hello")) text(">> STCMCU << is ready !\r\n");
    else if (IS("gain")) gain_command(argc);
    else if (IS("adc3")) {
        field(single(10)); field(single(11)); decimal(single(1),6); newline();
    } else if (IS("ch")) {
        field(ranged(10,11)); decimal(ranged(1,5),6); newline();
    } else if (IS("adc") || IS("2c")) dump(IS("2c"));
    else if (IS("window") || IS("m") || IS("2s")) {
        for (i=0; i<N; ++i) {
            if (IS("window")) field(window_at(i));
            else if (IS("m")) field(single(10));
            else {
                dual(&debug_reading);
                field(debug_reading.ch1); field(debug_reading.ch2); field(debug_reading.angle);
            }
            if (i%16==15) newline();
        }
    } else if (IS("2s1")) {
        dual(&debug_reading);
        field(debug_reading.ch1); field(debug_reading.ch2); decimal(debug_reading.angle,6); newline();
    } else if (IS("omega")) { decimal(omega,6); newline(); }
    else if (IS("angle") || IS("a")) {
        measure();
        if (range_value==INVALID) text(IS("a")?"EEE\r\n":"A5EEE\r\n");
        else {
            decimal(current.angle,6);
            if (IS("angle")) {
                tx(' '); field(current.ch1); field(current.ch2); number(range_value,0,' ');
            }
            newline();
        }
    } else if (IS("enh") || IS("dish")) {
        packed_mode=IS("enh");
        text(packed_mode?"send_pack set to 1 hex\r\n":"send_pack set to 0 str\r\n");
    } else if (IS("oe") || IS("od")) {
        /* Legacy host handshake only. No display hardware in this build. */
        text(IS("oe")?"OLED display enabled\r\n":"OLED display disabled\r\n");
    } else { text("Error command : "); text(tokens[0]); text(" !\r\n"); }
}

void input_byte(u8 c)
{
    tx(c);
    if (c=='\r' || c=='\\') {
        if (used) { line[used]=0; newline(); execute(); used=0; }
    } else if (c=='\b') {
        if (used) --used;
    } else if (c!='\n' && c && used<sizeof(line)-1) line[used++]=(char)c;
}
