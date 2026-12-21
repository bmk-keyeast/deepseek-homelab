# 기준 구성(2026-12-21): p150a + V100 + MI50 x2 + 4060 Ti + 2070S, V4.1-Flash-1214
# - 장치별 용량·대역폭을 따로 보고, 검증 토큰끼리 미스가 겹치지 않는다고 보는 보수적 모델
# - 콜드 행은 72블록(2304/32) 정수로 나눈다. 핫 행은 장치 용량 때문에 연속 LP(실행 계획에서 정수로 반올림)
# - 이동 행은 자기 노드 램 사본에서만 올리고, 교체 읽기는 전부 임계 경로에 더한다(최악)
# - 초안(DSpark)은 블록 한 번 계산: 비전문가 0.578GB + 층당 고유 전문가 + 마르코프 헤드 k회 + 본체 LM 헤드 1회
# - 적중률·수락률은 1017 실측. 사용: python mi50x2.py [main|cmp|worst|ram]
import sys, itertools, numpy as np
from scipy.optimize import linprog
L,N,P35,TOT=40,250,18.8006,288.78          # 층, 표본 토큰, FP4 전문가 MB, FP4 전체 GB
XS=[0,.25,.33,.46,.55]; HIT={"en":[0,.775,.848,.927,.958],"ko":[0,.872,.914,.959,.977],"code":[0,.701,.785,.889,.939]}
TOP={"en":.70,"ko":.82,"code":.64}          # 상위 10%가 받는 라우팅 비율(실측)
UM={1:6.0,2:9.7,3:12.8,4:15.6,5:18.1}
P0={"en":[.525,.414,.455,.30],"ko":[.561,.45,.857,.60],"code":[.889,.83,.838,.87]}
BASE=(67.5,44.6,44.6)                       # 소켓별 콜드 실효 GB/s = min(STREAM, 작업자 x 코어당 커널)
def pool(bw):                               # 정수 블록 분할과 그 유효 대역폭
    t=sum(bw); lo=[int(72*b/t) for b in bw]; best=None
    for add in itertools.product((0,1),repeat=len(bw)):
        x=[a+b for a,b in zip(lo,add)]
        if sum(x)==72:
            m=max(a/b for a,b in zip(x,bw)); best=min(best or (9e9,),(m,x))
    return 72/best[0],best[1]
def dev(mi,cap2070,n,draft,dense2,vis):
    lead=[("p150a",297,32-1.64-(7.93 if draft else 0)),("V100",540,15.0)]+[("MI50",1024*mi,15.0)]*2
    dn=lead[1:] if dense2 else lead; b=sum(x[1] for x in dn); d=[(a,w,c-(8.21*w/b if not(dense2 and a=="p150a") else 0)) for a,w,c in lead]
    return d+[("4060Ti",173,13.0+(1-vis))]+([("2070S",269,cap2070)] if cap2070 else [])+[("MI50f",1024*mi,15.0)]*(n-2), 8.21/b*1e3, b
def alloc(D,sz,u,bit,lmax,fmax,pb):         # 0: 상위 정적, 1: 나머지 정적, 2: 이동. 목적함수는 접근 횟수 x 전문가 크기
    n=len(D); A=[];b=[]; pk=[pb if x<4.25 else 1 for x in bit]
    for i in range(n):
        t=np.zeros(3*n+1); c=np.zeros(3*n+1)
        for k in range(3): f=pk[k] if i==0 else 1; t[k*n+i]=u[k]*bit[k]/4.25*1000/D[i][1]*f; c[k*n+i]=sz[k]*f
        t[-1]=-1; A+=[t,c]; b+=[0,D[i][2]+1e-6]
    for lo,hi,m in ((0,4,lmax),(4,n,fmax)): r=np.zeros(3*n+1); r[2*n+lo:2*n+hi]=1; A.append(r); b.append(m)
    E=np.zeros((3,3*n+1))
    for k in range(3): E[k,k*n:(k+1)*n]=1
    s=linprog(np.r_[np.zeros(3*n),1],A,b,E,np.ones(3),bounds=(0,None)); bw=np.array([x[1] for x in D])
    return [s.x[k*n:(k+1)*n]/bw*np.r_[pk[k],np.ones(n-1)] for k in range(3)] if s.success else None
def run(name,mi=.55,cap2070=7.,cold=3.25,warm=3.25,fa=.1,sync=9.,bw=BASE,ram=(88,120),shard=True,disc=.9,n=2,mv=.25,swaps=5,pb=1.,
        loss=0.,draft=True,dense2=False,vis=1.,dh=0.,dshard=False,quiet=False):
    # warm: VRAM의 상위 10% 외 비트, dh: 적중률 하락, dshard: 초안 비전문가 부분을 리더 GPU 4장에 분산
    rng=np.random.default_rng(1); D,dn,B0=dev(mi,cap2070,n,draft,dense2,vis); V=sum(x[2] for x in D)-loss; full=TOT/4.25; m=mv*V
    szA=fa*TOT; B=V-szA; share=fa+B/(full*warm); cGB=(1-share)*full*cold; cp=m*cold/warm; need=cGB+cp; LR,FR=ram; o=[]
    if need>LR+FR: print(f"{name:32s} 램 부족: {need:.0f}GB > {LR+FR}GB"); return
    P,blk=pool(bw); sm=P35*warm/4.25; sc=P35*cold/4.25; sw=swaps*sc/P
    for dm in P0:
        h=float(np.interp(share,XS,HIT[dm]))-dh; top=float(np.interp(fa,[.1,.25],[TOP[dm],HIT[dm][1]])); uA=min(top/(h+dh),.98); uM=(1-uA)*m/B
        al=alloc(D,[szA,B-m,m],[uA,1-uA-uM,uM],[4.25,warm,warm],min(LR/need,1),min(FR/need,1),pb)
        if al is None: print(name,"배치 불가"); return
        def st(k):
            U=UM[k]; miss=min(6*k*(1-h),U); nc=rng.poisson(miss,(N,L)); nh=rng.poisson(max(U-miss,0),(N,L))
            nA=rng.binomial(nh,uA); nM=rng.binomial(nh-nA,min(uM/(1-uA),1)); nS=nh-nA-nM
            hot=(nA[...,None]*al[0]*P35+nS[...,None]*al[1]*sm+nM[...,None]*al[2]*sm).max(-1)
            cd=np.where(nc>0,nc*sc/(P if shard else 44.6)+.05,0)
            return dn*(1+.03*(k-1))+np.maximum(hot,cd).sum(1).mean()+sync
        def dc(k):                          # 초안 k개 비용(ms)
            uq=128*(1-(1-3/128)**k); w=B0 if dshard else 297
            return (578+66*k)/w+3*uq*P35/297+1324/B0+(3*sync/L if dshard else 0)
        base=1000/(st(1)+sw); best=dd0=0
        for dd in (range(1,5) if draft else ()):
            t=1+sum(np.prod([p*disc for p in P0[dm][:i+1]]) for i in range(dd)); v=1000*t/(st(dd+1)+dc(dd)+sw*t)
            if v>best: best,dd0=v,dd
        o.append((base,best,dd0))
    print(f"{name:32s} VRAM {V:.1f} ({share:.1%}) 콜드 {cGB:.0f} 램 {need:.0f} 블록 {'/'.join(map(str,blk))} | "+" / ".join(f"{x[0]:.1f}" for x in o)+" | DSpark "+(" / ".join(f"{x[1]:.1f}({x[2]})" for x in o) if draft else "-"),flush=True)
W4=dict(warm=4.25)
if __name__=="__main__":
    j=sys.argv[1] if len(sys.argv)>1 else "all"; C1=(67.5,)+BASE
    if j in("main","all"):
        for t,k in (("혼합",{}),("VRAM FP4",W4)):
            run(t+" 중간 9ms",**k); run(t+" 최상 5.5ms",sync=5.5,disc=1.,**k); run(t+" 최상+CPU1",sync=5.5,disc=1.,bw=C1,ram=(176,120),**k)
        for y in (7.,8.,10.): run(f"혼합 동기화 {y:.0f}ms",sync=y)
    if j in("cmp","all"):
        run("혼합, DSpark 끔",draft=False); run("VRAM FP4, DSpark 끔",draft=False,**W4)
        run("초안 분산",dshard=True); run("VRAM FP4, 초안 분산",dshard=True,**W4); run("수락 x0.5",disc=.5)
        run("p150a 4.5b 저장",pb=4.5/3.25,loss=5.); run("MI50 30%",mi=.3); run("램 80%",bw=[x*.8 for x in BASE]); run("CPU2 48GB/s",bw=(48,44.6,44.6))
        run("dense 2스택",dense2=True); run("비전 끔",vis=0.); run("리더 DDR4-2666",bw=(84.4,44.6,44.6)); run("2070S 제외",cap2070=0); run("콜드 통째",shard=False); run("MI50 x4, 2070S 없음",n=4,cap2070=0)
    if j in("worst","all"):
        W=dict(sync=12.,mi=.3,bw=[x*.8 for x in BASE],dh=.05,disc=.5)
        run("누적 최악, 혼합",**W); run("누적 최악, 혼합 FP4 20%",fa=.2,**W); run("누적 최악, VRAM FP4",**W,**W4); run("누적 최악, DSpark 끔",draft=False,**W)
        run("나쁨 12ms 수락 80%",sync=12.,disc=.8)
    if j in("ram","all"):
        run("CPU1 +96GB, 혼합",bw=C1,ram=(176,120)); run("CPU1 +96GB, VRAM FP4",bw=C1,ram=(176,120),**W4); run("CPU1 +96GB, 전부 FP4",bw=C1,ram=(176,120),cold=4.25,**W4); run("소켓2 32GBx4, 전부 FP4",ram=(88,184),cold=4.25,**W4); run("FP4 20%",fa=.2)
