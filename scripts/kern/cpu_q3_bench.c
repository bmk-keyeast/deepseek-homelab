// 콜드 전문가 CPU 커널 벤치: 3.25비트(8칸 표 ±1,3,5,9)와 FP4(4.25비트) 행 내적, AVX2
// 활성값은 int8 + 32개마다 스케일. 블록 = 32개 그룹 8개(가중치 256개).
//   Q3 블록 104B: 크기 2비트 64B + 부호 32B + 스케일 8B / FP4 블록 136B: 니블 128B + 스케일 8B
#include <immintrin.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <time.h>
#include <x86intrin.h>
#define G 160            // 행당 그룹 (5120 / 32)
#define NB (G/8)
#define B3 104
#define B4 136
static float TAB[256]; static int8_t ax[G*32] __attribute__((aligned(32))), x[G*32] __attribute__((aligned(32))); static float xs[G];
static const int8_t L3[8]={1,3,5,9,-1,-3,-5,-9}, L4[16]={0,1,2,3,4,6,8,12,0,-1,-2,-3,-4,-6,-8,-12};
static double now(){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec+t.tv_nsec*1e-9;}
static inline __m256 grp(__m256 a,__m256i w,int g,uint8_t s){
  __m256i p=_mm256_maddubs_epi16(_mm256_load_si256((__m256i*)(ax+g*32)),_mm256_sign_epi8(w,_mm256_load_si256((__m256i*)(x+g*32))));
  return _mm256_fmadd_ps(_mm256_cvtepi32_ps(_mm256_madd_epi16(p,_mm256_set1_epi16(1))),_mm256_mul_ps(_mm256_broadcast_ss(&TAB[s]),_mm256_broadcast_ss(&xs[g])),a);}
static float hsum(__m256 a){float t[8];_mm256_storeu_ps(t,a);float s=0;for(int i=0;i<8;i++)s+=t[i];return s;}
__attribute__((noinline)) float dot3(const uint8_t*p){
  const __m256i lut=_mm256_broadcastsi128_si256(_mm_setr_epi8(1,3,5,9,-1,-3,-5,-9,0,0,0,0,0,0,0,0)),m3=_mm256_set1_epi8(3),m4=_mm256_set1_epi8(4);
  __m256 a=_mm256_setzero_ps(),b=a;
  for(int k=0;k<NB;k++,p+=B3){
    __asm__ volatile("# LLVM-MCA-BEGIN q3":::"memory");
    __m256i l0=_mm256_loadu_si256((__m256i*)p),l1=_mm256_loadu_si256((__m256i*)(p+32)),h=_mm256_loadu_si256((__m256i*)(p+64)); const uint8_t*s=p+96; int g=k*8;
#define W(l,sh,hh) _mm256_shuffle_epi8(lut,_mm256_or_si256(_mm256_and_si256(sh?_mm256_srli_epi16(l,sh):l,m3),_mm256_and_si256(hh,m4)))
    a=grp(a,W(l0,0,_mm256_slli_epi16(h,2)),g,s[0]);   b=grp(b,W(l0,2,_mm256_slli_epi16(h,1)),g+1,s[1]);
    a=grp(a,W(l0,4,h),g+2,s[2]);                      b=grp(b,W(l0,6,_mm256_srli_epi16(h,1)),g+3,s[3]);
    a=grp(a,W(l1,0,_mm256_srli_epi16(h,2)),g+4,s[4]); b=grp(b,W(l1,2,_mm256_srli_epi16(h,3)),g+5,s[5]);
    a=grp(a,W(l1,4,_mm256_srli_epi16(h,4)),g+6,s[6]); b=grp(b,W(l1,6,_mm256_srli_epi16(h,5)),g+7,s[7]);
    __asm__ volatile("# LLVM-MCA-END":::"memory");
  } return hsum(_mm256_add_ps(a,b));}
__attribute__((noinline)) float dot4(const uint8_t*p){
  const __m256i lut=_mm256_broadcastsi128_si256(_mm_loadu_si128((__m128i*)L4)),m=_mm256_set1_epi8(15);
  __m256 a=_mm256_setzero_ps(),b=a;
  for(int k=0;k<NB;k++,p+=B4){
    __asm__ volatile("# LLVM-MCA-BEGIN fp4":::"memory");
    const uint8_t*s=p+128; int g=k*8;
#pragma GCC unroll 4
    for(int j=0;j<4;j++){ __m256i q=_mm256_loadu_si256((__m256i*)(p+32*j));
      a=grp(a,_mm256_shuffle_epi8(lut,_mm256_and_si256(q,m)),g+2*j,s[2*j]);
      b=grp(b,_mm256_shuffle_epi8(lut,_mm256_and_si256(_mm256_srli_epi16(q,4),m)),g+2*j+1,s[2*j+1]); }
    __asm__ volatile("# LLVM-MCA-END":::"memory");
  } return hsum(_mm256_add_ps(a,b));}
static double ref(const uint8_t*p,int q3){ double t=0;
  for(int k=0;k<NB;k++,p+=q3?B3:B4) for(int j=0;j<8;j++){ int64_t s=0;
    for(int i=0;i<32;i++){ int w; if(q3){int m=(p[(j/4)*32+i]>>(2*(j%4)))&3,h=(p[64+i]>>j)&1; w=L3[m|h<<2];} else w=L4[(p[(j/2)*32+i]>>(4*(j%2)))&15]; s+=w*x[(k*8+j)*32+i]; }
    t+=(double)s*TAB[p[(q3?96:128)+j]]*xs[k*8+j]; } return t;}
typedef struct{uint8_t*p;size_t n;int mode,rep;double sink;}job;     // mode 0 읽기, 1 q3, 2 fp4
static size_t rowb(int m){return m==2?NB*B4:NB*B3;}
static void*work(void*v){job*j=v;size_t rb=rowb(j->mode),n=j->n/rb;double s=0;
  for(int r=0;r<j->rep;r++){ if(j->mode==0){__m256i a=_mm256_setzero_si256(),b=a,c=a,d=a;for(size_t i=0;i+128<=n*rb;i+=128){a=_mm256_xor_si256(a,_mm256_loadu_si256((__m256i*)(j->p+i)));b=_mm256_xor_si256(b,_mm256_loadu_si256((__m256i*)(j->p+i+32)));c=_mm256_xor_si256(c,_mm256_loadu_si256((__m256i*)(j->p+i+64)));d=_mm256_xor_si256(d,_mm256_loadu_si256((__m256i*)(j->p+i+96)));}
      __asm__ volatile(""::"x"(a),"x"(b),"x"(c),"x"(d):"memory");}
    else for(size_t i=0;i<n;i++)s+=j->mode==1?dot3(j->p+i*rb):dot4(j->p+i*rb); __asm__ volatile("":::"memory");} j->sink=s;return 0;}
static double bench(uint8_t*buf,size_t per,int T,int mode,int rep){ double best=0; for(int t=0;t<5;t++){pthread_t h[64];job J[64];double t0=now();
    for(int i=0;i<T;i++){J[i]=(job){buf+i*per,per,mode,rep,0};pthread_create(&h[i],0,work,&J[i]);} for(int i=0;i<T;i++)pthread_join(h[i],0);
    double g=(double)(per/rowb(mode)*rowb(mode))*rep*T/(now()-t0)/1e9; if(g>best)best=g;} return best;}
int main(int c,char**v){int T=c>1?atoi(v[1]):4; size_t per=512ull<<20; uint8_t*buf=aligned_alloc(4096,per*T); uint64_t z=88172645463325252ull;
  for(size_t i=0;i<per*T/8;i++){z^=z<<13;z^=z>>7;z^=z<<17;((uint64_t*)buf)[i]=z;}
  for(int i=0;i<256;i++)TAB[i]=exp2f((i-128)/16.f); for(int i=0;i<G*32;i++){x[i]=(int8_t)(buf[i*7+3]%255-127);ax[i]=abs(x[i]);} for(int i=0;i<G;i++)xs[i]=exp2f((float)(buf[i]%5)-2);
  double e=0; for(int m=1;m<=2;m++)for(int r=0;r<2000;r++){const uint8_t*p=buf+r*rowb(m);double a=m==1?dot3(p):dot4(p),b=ref(p,m==1);double mag=0;for(int k=0;k<G;k++)mag+=0;(void)mag;double d=fabs(a-b)/(fabs(b)+1e6);if(d>e)e=d;}
  printf("정답 대조 4000행: 최대 상대차 %.2e %s\n",e,e<1e-4?"OK":"FAIL"); if(e>=1e-4)return 1;
  double t0=now();uint64_t r=1;for(long i=0;i<400000000;i++){__asm__ volatile("add $1,%0":"+r"(r));} double ghz=.4/(now()-t0); printf("코어 클럭 추정 %.2f GHz\n",ghz);
  const char*N[3]={"읽기만","Q3 3.25b","FP4 4.25b"};
  for(int m=1;m<=2;m++){double g=bench(buf,128<<10,1,m,4000);printf("L2 상주 1스레드 %-10s %6.2f GB/s  %.2f B/cycle  %.2f G가중치/s\n",N[m],g,g/ghz,g*8/(m==1?3.25:4.25));}
  for(int n=1;n<=T;n*=2)for(int m=0;m<3;m++)printf("RAM %d스레드 %-10s %6.2f GB/s\n",n,N[m],bench(buf,per,n,m,1)); return 0;}
