# 기준 구성(2026-12-21): p150a + V100 + MI50 x2 + 4060 Ti + 2070S, V4.1-Flash-1214 혼합 비트
# - 장치별 용량·대역폭을 따로 보고, 검증 토큰끼리 미스가 겹치지 않는다고 보는 보수적 모델
# - 이동 영역 행은 자기 노드 램 사본에서만 올린다. 교체 읽기는 전부 임계 경로에 더한다(최악)
# - 적중률·수락률은 1017 실측. 사용: python mi50x2.py [main|cmp]
import sys, numpy as np
from scipy.optimize import linprog
L,N,P35,TOT=40,250,18.8006,288.78          # 층, 표본 토큰, FP4 전문가 MB, FP4 전체 GB
LR,FR=96-8,128-8                            # 콜드와 이동 사본에 쓸 수 있는 램
XS=[0,.25,.33,.46,.55]; HIT={"en":[0,.775,.848,.927,.958],"ko":[0,.872,.914,.959,.977],"code":[0,.701,.785,.889,.939]}
TOP={"en":.70,"ko":.82,"code":.64}          # 상위 10%가 받는 라우팅 비율(실측)
UM={1:6.0,2:9.7,3:12.8,4:15.6,5:18.1}
P0={"en":[.525,.414,.455,.30],"ko":[.561,.45,.857,.60],"code":[.889,.83,.838,.87]}
def dev(mi,cap2070,n):
    lead=[("p150a",297,32-7.93-1.64),("V100",540,15.0)]+[("MI50",1024*mi,15.0)]*2
    b=sum(x[1] for x in lead); d=[(a,w,c-8.21*w/b) for a,w,c in lead]
    return d+[("4060Ti",173,13.0)]+([("2070S",269,cap2070)] if cap2070 else [])+[("MI50f",1024*mi,15.0)]*(n-2), 8.21/b*1e3
def alloc(D,sz,u,lmax,fmax,pb):             # 0: FP4 정적, 1: 저비트 정적, 2: 이동. 장치별 행 몫을 LP로
    n=len(D); A=[];b=[]
    for i in range(n):
        t=np.zeros(3*n+1); c=np.zeros(3*n+1)
        for k in range(3): f=pb if i==0 and k else 1; t[k*n+i]=u[k]*1000/D[i][1]*f; c[k*n+i]=sz[k]*f
        t[-1]=-1; A+=[t,c]; b+=[0,D[i][2]+1e-6]
    for lo,hi,m in ((0,4,lmax),(4,n,fmax)): r=np.zeros(3*n+1); r[2*n+lo:2*n+hi]=1; A.append(r); b.append(m)
    E=np.zeros((3,3*n+1))
    for k in range(3): E[k,k*n:(k+1)*n]=1
    s=linprog(np.r_[np.zeros(3*n),1],A,b,E,np.ones(3),bounds=(0,None)); bw=np.array([x[1] for x in D])
    return [s.x[k*n:(k+1)*n]/bw*(np.r_[pb,np.ones(n-1)] if k else 1) for k in range(3)] if s.success else None
def run(name,mi=.55,cap2070=7.,lowb=3.25,fa=.1,sync=9.,pool=67.5+2*44.6,shard=True,disc=.9,n=2,mv=.25,swaps=5,pb=1.,loss=0.):
    # fa: FP4로 두는 전문가 비율, pb: p150a에서 저비트 전문가의 크기 배수, loss: 비워 두는 VRAM
    rng=np.random.default_rng(1); D,dn=dev(mi,cap2070,n); V=sum(x[2] for x in D)-loss; full=TOT/4.25; m=mv*V
    szA=fa*TOT; B=V-szA; share=fa+B/(full*lowb); cold=(1-share)*full*lowb; ram=cold+m
    if ram>LR+FR: print(f"{name:34s} 램 부족: 콜드 {cold:.0f} + 이동 사본 {m:.0f} = {ram:.0f}GB > {LR+FR}GB"); return
    o=[]; sm=P35*lowb/4.25; sw=swaps*sm/pool
    for dm in P0:
        h=float(np.interp(share,XS,HIT[dm])); top=float(np.interp(fa,[.1,.25],[TOP[dm],HIT[dm][1]])); uA=min(top/h,.98); uM=(1-uA)*m/B
        al=alloc(D,[szA,B-m,m],[uA,1-uA-uM,uM],min(LR/ram,1),min(FR/ram,1),pb)
        if al is None: print(name,"배치 불가"); return
        def st(k):
            U=UM[k]; miss=min(6*k*(1-h),U); nc=rng.poisson(miss,(N,L)); nh=rng.poisson(max(U-miss,0),(N,L))
            nA=rng.binomial(nh,uA); nM=rng.binomial(nh-nA,min(uM/(1-uA),1)); nS=nh-nA-nM
            hot=(nA[...,None]*al[0]*P35+nS[...,None]*al[1]*sm+nM[...,None]*al[2]*sm).max(-1)
            cd=np.where(nc>0,nc*sm/(pool if shard else 44.6)+.05,0)
            return dn*(1+.03*(k-1))+np.maximum(hot,cd).sum(1).mean()+sync
        base=1000/(st(1)+sw); best=dd0=0
        for dd in range(1,5):
            t=1+sum(np.prod(P0[dm][:i+1]) for i in range(dd))*disc; v=1000*t/(st(dd+1)+.4+.3*dd+sw*t)
            if v>best: best,dd0=v,dd
        o.append((base,best,dd0,h))
    print(f"{name:34s} VRAM {V:.1f} ({share:.1%}) 콜드 {cold:.1f} 램 {ram:.0f}GB | "+" / ".join(f"{x[0]:.1f}" for x in o)+" | DSpark "+" / ".join(f"{x[1]:.1f}({x[2]})" for x in o),flush=True)
P=67.5+2*44.6; j=sys.argv[1] if len(sys.argv)>1 else "all"
if __name__=="__main__" and j in("main","all"):
    run("나쁨: 12ms, 수락 80%",sync=12.,disc=.8)
    run("중간: 9ms, 수락 90%")
    run("최상: 5.5ms",sync=5.5,disc=1.)
    run("최상 + CPU1 DDR4 풀",sync=5.5,disc=1.,pool=P+67.5)
    for y in (7.,8.,10.): run(f"동기화 {y:.0f}ms",sync=y)
if __name__=="__main__" and j in("cmp","all"):
    run("전부 FP4",lowb=4.25)
    run("FP4 비율 20%",fa=.2)
    run("저비트를 2.83비트로",lowb=2.83)
    run("2070S 제외",cap2070=0)
    run("p150a 저비트 4.5비트 저장",pb=4.5/3.25,loss=5.)
    run("MI50 커널 효율 30%",mi=.3)
    run("램 풀 80%",pool=P*.8)
    run("교체 없음 비용만 제거",swaps=0)
    run("콜드 통째 배치",shard=False)
    run("MI50 x4, 2070S 없음",n=4,cap2070=0)
