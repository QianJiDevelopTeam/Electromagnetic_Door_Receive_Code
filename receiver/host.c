/* PC-only board model and regression tests. Not part of Receiver.uvproj. */
#include "rx.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static float amplitude1=80, amplitude2=40;
static unsigned calls, fail_on;
static u8 wrong_tag, gain;
static char output[32768];
static size_t pos;

#define CHECK(expr) do { if (!(expr)) { \
    fprintf(stderr,"FAIL line %d: %s\n",__LINE__,#expr); exit(1); } } while (0)

void tx(u8 c)
{
    CHECK(pos+1<sizeof(output));
    output[pos++]=(char)c;
    output[pos]=0;
}

void delay_ms(u16 ms) { (void)ms; }
void gain_init(void) { gain=0; }
void set_gain(u8 level) { gain=level; }

u8 dma_run(u16 mask)
{
    static const int scale[]={1,11,44,55,88,110,176,352};
    int ch,i,off=0,v;
    u32 sum;
    double amp;
    if (++calls==fail_on) return 0;
    for (ch=0;ch<16;++ch) {
        if (!(mask & (1U<<ch))) continue;
        CHECK(off<2*BLOCK);
        amp=ch==10 || ch==11 ? amplitude1 : amplitude2;
        if (ch==11 || ch==5) amp*=scale[gain];
        sum=0;
        for (i=0;i<N;++i) {
            v=(int)(2048.5 + amp*sin(i*(double)omega));
            if (v>4095) v=4095;
            if (v<0) v=0;
            sum+=v;
            samples[off+2*i]=(u8)(v>>8);
            samples[off+2*i+1]=(u8)v;
        }
        samples[off+512]=wrong_tag ? 255 : (u8)ch;
        samples[off+513]=(u8)(sum%N);
        samples[off+514]=(u8)((sum/N)>>8);
        samples[off+515]=(u8)(sum/N);
        off+=BLOCK;
    }
    return 1;
}

static void reset_output(void) { pos=0; output[0]=0; }

static void command(const char *s)
{
    reset_output();
    while (*s) input_byte((u8)*s++);
    input_byte('\r');
}

static void tests(void)
{
    int i,n;
    unsigned before;
    static const float limits[]={11,44,55,88,110,176,352};
    Reading r;
    make_tables(0xe1,0x28);
    CHECK(fabs(omega-942477.75*378/40000000)<0.00001);
    make_tables(0,0x28);
    CHECK(fabs(omega-6.78584)<0.00001);
    CHECK(window_at(0)==0 && window_at(128)==1 && window_at(255)==1.0f/128);
    for (i=0;i<7;++i) {
        CHECK(choose_gain(limits[i]-0.01f)==i);
        CHECK(choose_gain(limits[i])==i+1);
    }
    CHECK(!capture(16,5) && !capture(5,5) && !capture(1,16));
    wrong_tag=1; CHECK(!capture(10,1)); wrong_tag=0;
    CHECK(capture(10,1)==2 && raw_byte(512)==10 && raw_byte(1028)==1);
    CHECK(raw_byte(513)!=0 && raw_byte(514)==8);
    dual(&r);
    CHECK(fabs(r.ch1-40)<0.5 && fabs(r.ch2-20)<0.5 && fabs(r.angle-1.10715)<0.004);
    CHECK(capture(1,10)==2 && raw_byte(512)==1 && raw_byte(1028)==10);
    dual(&r); CHECK(fabs(r.angle-0.46365)<0.004);
    CHECK(fabs(single(10)-20)<0.2);
    dual(&r); CHECK(!r.ch1 && !r.ch2 && !r.angle);
    /* 256 samples span 20.48 cycles; leakage puts both peaks just above 40/200. */
    amplitude2=-40; before=calls; measure();
    CHECK(calls==before+2 && gain==1 && range_value==24 && current.angle < -1.10f);
    fail_on=calls+2; measure(); CHECK(range_value==INVALID && current.ch1==0);
    reset_output(); report(); CHECK(!strcmp(output,"\xaa\x55\x11" "EEE\r\n"));
    amplitude1=400; before=calls; measure(); CHECK(calls==before+1 && range_value==4);
    amplitude1=amplitude2=0; measure(); CHECK(range_value==999 && !current.angle);
    command("hello"); CHECK(!strcmp(output,"hello\r\r\n>> STCMCU << is ready !\r\n"));
    command("gain '7'"); CHECK(strstr(output,"Usage:"));
    command("gain +07"); CHECK(gain==7 && strstr(output,"Set Gain:7"));
    command("gain -1"); CHECK(gain==7 && strstr(output,"Usage:"));
    command("bad arg"); CHECK(strstr(output,"Error command : bad !\r\n"));
    command("gain 8"); CHECK(gain==7 && strstr(output,"Usage:"));
    command("hellx\bo\\"); CHECK(strstr(output,"is ready"));
    command("dish"); CHECK(!packed_mode);
    current.angle=0.125f; range_value=3;
    reset_output(); report(); CHECK(!strcmp(output,"A5+0.1250\r\n"));
    command("enh"); reset_output(); report();
    CHECK(!strcmp(output,"\xaa\x55\x11" "0.1250\r\n\xaa\x55\x22" "  3\r\n"));
    fail_on=calls+1; command("angle"); CHECK(strstr(output,"A5EEE"));
    before=calls; cycle_measure(); CHECK(calls==before && range_value==INVALID);
    cycle_measure(); CHECK(calls==before+1 && range_value==999);
    fail_on=calls+1; command("a"); CHECK(strstr(output,"\nEEE"));
    command("omega"); CHECK(strstr(output,"6.785"));
    command("2c"); n=0;
    for (i=0;output[i];++i) if (output[i]==' ') ++n;
    CHECK(n==1032);
    command("adc"); CHECK(strstr(output,"08 00 "));
    command("window"); CHECK(strstr(output,"0.000000 0.007813 "));
    command("2s1"); CHECK(strstr(output,"0.000000 0.000000 0.000000"));
    command("2s"); CHECK(pos>6800);
    before=calls; command("m"); CHECK(calls==before+256);
    before=calls; command("adc3"); command("ch"); CHECK(calls==before+9);
    for (i=0;i<300;++i) input_byte('x');
    input_byte('\r'); CHECK(strstr(output,"Error command"));
    puts("PASS: DMA, DSP, gain, failures, commands and UART frames");
}

int main(int argc, char **argv)
{
    char cmd[256];
    make_tables(0,0x28); serial_start();
    if (argc==2 && !strcmp(argv[1],"--test")) { tests(); return 0; }
    puts("AI8051U PC simulation (ADCTIM=0). Use signal 80 -40, angle, ch, omega, hello, frame or quit.");
    fputs(output,stdout);
    cycle_measure();
    for (;;) {
        fputs("> ",stdout); fflush(stdout);
        if (!fgets(cmd,sizeof(cmd),stdin)) break;
        cmd[strcspn(cmd,"\r\n")]=0;
        if (!strcmp(cmd,"quit")) break;
        if (!strncmp(cmd,"signal ",7)) {
            float a,b;
            if (sscanf(cmd+7,"%f %f",&a,&b)!=2 || !(fabs(a)<=2048 && fabs(b)<=2048)) {
                puts("signal CH1 CH2 (each -2048..2048)"); continue;
            }
            amplitude1=a; amplitude2=b; command("angle");
        } else if (!strcmp(cmd,"frame")) {
            size_t j;
            cycle_measure(); reset_output(); report();
            for (j=0;j<pos;++j) printf("%02X ",(unsigned char)output[j]);
            puts(""); continue;
        } else command(cmd);
        fputs(output,stdout);
    }
    return 0;
}
