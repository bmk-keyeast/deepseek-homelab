# 기준 구성(2026-12-21): p150a + V100 + MI50 x2 + 4060 Ti + 2070S, V4.1-Flash-1214 혼합 비트
# 장치별 용량·대역폭을 따로 보고, 검증 토큰끼리 미스가 겹치지 않는다고 보는 보수적 모델.
# 적중률·수락률은 1017 실측. 사용: python mi50x2.py
import numpy as np
from scipy.optimize import linprog
rng=np.random.default_rng(1); L=40; N=250; P35=18.8006; TOT=288.78
XS=[0,.25,.33,.46,.55]; HIT={"en":[0,.775,.848,.927,.958],"ko":[0,.872,.914,.959,.977],"code":[0,.701,.785,.889,.939]}
TOP={"en":.70,"ko":.82,"code":.64}          # 상위 10%가 받는 라우팅 비율(실측)
UM={1:6.0,2:9.7,3:12.8,4:15.6,5:18.1}
P0={"en":[.525,.414,.455,.30],"ko":[.561,.45,.857,.60],"code":[.889,.83,.838,.87]}
def dev(mi,cap2070=7.0,n=2):
    lead=[("p150a",297,32-7.93-1.64),("V100",540,15.0)]+[("MI50",1024*mi,15.0)]*2
    b=sum(x[1] for x in lead); d=[(a,w,c-8.21*w/b) for a,w,c in lead]
    f=[("4060Ti",173,13.0)]+([("2070S",269,cap2070)] if cap2070 else [])+[("MI50f",1024*mi,15.0)]*(n-2)
    return d+f,8.21/b*1e3
def alloc(D,szA,szB,u):                     # A: 상위 10%, B: 나머지 핫. 행 몫을 LP로 배치
    n=len(D); bw=np.array([x[1] for x in D]); cap=np.array([x[2] for x in D])
    c=np.r_[np.zeros(2*n),1]; A=[];b=[]
    for i in range(n):
        r=np.zeros(2*n+1); r[i]=u*1000/bw[i]; r[n+i]=(1-u)*1000/bw[i]; r[-1]=-1; A.append(r); b.append(0)
        r=np.zeros(2*n+1); r[i]=szA; r[n+i]=szB; A.append(r); b.append(cap[i]+1e-6)
    E=np.zeros((2,2*n+1)); E[0,:n]=1; E[1,n:2*n]=1
    s=linprog(c,A,b,E,[1,1],bounds=(0,None)); assert s.success,s.message
    return s.x[:n]/bw,s.x[n:2*n]/bw
def run(name,mi=.55,cap2070=7.,vb=4.25,cb=4.25,sync=9.,pool=67.5+2*44.6,shard=True,disc=.9,n=2,warm=None):
    # vb: 상위 10% 비트, warm: 나머지 VRAM 비트, cb: 콜드 비트
    warm=warm or vb; D,dn=dev(mi,cap2070,n); V=sum(x[2] for x in D); full=TOT/4.25
    szA=.1*full*vb; share=.1+(V-szA)/(full*warm); cold=(1-share)*full*cb
    o=[]
    for dm in P0:
        h=float(np.interp(share,XS,HIT[dm])); u=min(TOP[dm]/h,.98); a,b=alloc(D,szA,V-szA,u)
        def st(m):
            U=UM[m]; miss=min(6*m*(1-h),U)             # 미스는 토큰끼리 안 겹친다고 봄(보수적)
            nc=rng.poisson(miss,(N,L)); nh=rng.poisson(max(U-miss,0),(N,L)); na=rng.binomial(nh,u); nb=nh-na
            hot=(na[...,None]*a*P35*vb/4.25+nb[...,None]*b*P35*warm/4.25).max(-1)
            cd=np.where(nc>0,nc*P35*cb/4.25/(pool if shard else 44.6)+.05,0)
            return dn*(1+.03*(m-1))+np.maximum(hot,cd).sum(1).mean()+sync
        base=1000/st(1); best=0;dd0=0
        for dd in range(1,5):
            t=1+sum(np.prod(P0[dm][:i+1]) for i in range(dd))*disc
            v=1000*t/(st(dd+1)+.4+.3*dd)
            if v>best: best,dd0=v,dd
        o.append((base,best,dd0,h))
    print(f"{name:34s} VRAM {V:5.1f} ({share:.1%}) 콜드 {cold:5.1f}GB dense {dn:.2f} | "+" / ".join(f"{x[0]:.1f}" for x in o)+" | DSpark "+" / ".join(f"{x[1]:.1f}({x[2]})" for x in o)+" | hit "+"/".join(f"{x[3]:.0%}" for x in o))
MIX=dict(warm=3.25,cb=3.25); P=67.5+2*44.6
if __name__=="__main__":
    print("== 기준 구성 (상위 10% FP4, 나머지 3.25비트)")
    run("나쁨: 12ms, 수락 80%",sync=12.,disc=.8,**MIX)
    run("중간: 9ms, 수락 90%",sync=9.,disc=.9,**MIX)
    run("최상: 5.5ms",sync=5.5,disc=1.,**MIX)
    run("최상 + CPU1 DDR4 풀",sync=5.5,disc=1.,pool=P+67.5,**MIX)
    print("== 비교 (중간 조건)")
    run("전부 FP4")
    run("VRAM FP4 + 콜드 3.25",cb=3.25)
    run("콜드 2.75",warm=3.25,cb=2.75)
    run("2070S 제외",cap2070=0,**MIX)
    run("MI50 커널 효율 30%",mi=.3,**MIX)
    run("콜드 통째 배치",shard=False,**MIX)
    run("MI50 x4, 2070S 없음",n=4,cap2070=0,**MIX)
