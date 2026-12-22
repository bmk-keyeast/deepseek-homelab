# 긴 문맥 decode 감소와 프리필(TTFT) 어림. 2단계 구성, dense는 V100 + MI50 2장
# 사용: python prefill_ctx.py
import numpy as np
# --- 긴 문맥: KV + 인덱서 키는 토큰당 3.2KB(02-model-placement). 상한 = 전부 읽기, 하한 = top-512 + 인덱서 후보 16,384개만
bw=(900*.65+2*1024*.55)                           # dense 장치 실효 GB/s
for eng,step in (("E1",1000/42),("E2",1000/66)):  # mc1214.py P50 스텝 ms (12개 평균, DSpark 없음)
    row=[]
    for C in (4096,32768,131072,200000):
        hi=C*3.2e3/bw/1e6; lo=(38*512*1152+8*min(C,16384)*128+C/8*128)/bw/1e6
        row.append(f"{C//1024}K {-lo/(step+lo):+.1%}~{-hi/(step+hi):+.1%}")
    print(f"긴 문맥 decode 변화 {eng}:", " | ".join(row))
# --- 프리필: 청크 n토큰. 램의 콜드 148GB를 노드별로 GPU에 흘리거나(PCIe) CPU가 직접 계산
cold={"leader":148*31/72,"follower":148*41/72}    # GB, 블록 31/20/21
pcie={"leader":12.5+6.3+6.3*2,"follower":6.3+12.5} # 실효 GB/s: p150a x16, V100·MI50 x8 / 4060 Ti x8, 2070S x16 (PCIe 3.0)
cpu={"leader":1.6,"follower":0.9}                 # CPU 실효 TFLOP/s (8259CL 2개 AVX-512, 2686 v4 2개 AVX2, 이론의 약 40%)
gpu=245                                           # GPU 실효 TFLOP/s 합 (V100 60, p150a 100, MI50 12x2, 4060 Ti 25, 2070S 25 어림)
miss=.15                                          # 라우팅 중 콜드로 가는 비율(재생 적중률 85%)
for n in (1024,4096,8192,16384):
    node=[]
    for k in cold:
        st=cold[k]/pcie[k]; cp=n*17e9*miss*(cold[k]/148)/(cpu[k]*1e12)   # 다 흘리기 / 콜드를 CPU가 계산
        node.append(min(st,cp,max(st*.5,cp*.5)))                          # 반반 섞기까지 중 가장 빠른 것
    t=max(max(node),n*30e9/(gpu*1e12))+40*14*20e-6
    print(f"프리필 청크 {n:>5}: 약 {t:.1f}s -> {n/t:,.0f} t/s")
for P in (1024,4096,32768,131072):
    ch=1024 if P<=1024 else 4096 if P<=4096 else 16384; nch=-(-P//ch)
    t=nch*max(max(min(cold[k]/pcie[k],ch*17e9*miss*(cold[k]/148)/(cpu[k]*1e12),max(cold[k]/pcie[k]*.5,ch*17e9*miss*(cold[k]/148)/(cpu[k]*1e12)*.5)) for k in cold),ch*30e9/(gpu*1e12))
    print(f"TTFT {P//1024}K 프롬프트: 약 {t:.0f}s (청크 {ch//1024}K)")
