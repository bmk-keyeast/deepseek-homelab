# 몬테카를로 속도 예측: 실제 1214 라우팅 기록 12개 글(새 주제 + 프롬프트 선적재) 위에서
# 장치 대역폭·커널 고정비·동기화·램·수락률을 범위 안에서 뽑아 2단계 구성의 t/s 분포를 낸다.
# 동기화는 9ms 고정값 대신 층마다 아래에서 위로 쌓는다:
#   층 = dense(바이트/대역폭 + 단계 수 x 장치 고정비) + 노드 안 왕복 + max(GPU 전문가 + 3단계 x 고정비, CPU 미스) + 노드 간 2구간 + 지터
# p150a 고정비는 tt-metal 공식 표(Llama 3.1 8B, p150, batch 32, 33.1 t/s/u)에서 역산: 층당 약 400µs, 연산당 20~35µs
# 엔진 E1 = 커널을 그래프/trace로 띄우는 첫 엔진, E2 = 영속 커널 + 도어벨(목표). 사용: python mc1214.py [표본 수] 기록.npz ...
import sys, os, numpy as np
from concurrent.futures import ProcessPoolExecutor
NS=int(sys.argv[1]) if len(sys.argv)>1 and sys.argv[1].isdigit() else int(os.environ.get("MC_NS",200)); os.environ["MC_NS"]=str(NS)
FILES=[a for a in sys.argv[1:] if a.endswith(".npz")] or os.environ["MC_FILES"].split("|"); os.environ["MC_FILES"]="|".join(FILES)
sys.argv=["replay.py",FILES[0],"2",".30"]; sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
import replay as Q; M=Q.M
Z=[np.load(f) for f in FILES]; Q.R=np.concatenate([z["routes"].astype(int) for z in Z],1); NAMES=[str(c) for z in Z for c in z["chunks"]]
NN=np.concatenate([z["mtp_n"] for z in Z]); AA=np.concatenate([z["mtp_acc"] for z in Z]); H=Q.R.shape[2]//2; C=len(NAMES)
allp=[(AA[:,k].sum()+1)/(NN[:,k].sum()+2) for k in range(4)]; P0=[[(AA[i,k]+10*allp[k])/(NN[i,k]+10) for k in range(4)] for i in range(C)]
L=40
def counts(i):                                   # 글 i: 새 주제 + 프롬프트 512토큰 선적재 재생 -> 창 크기별 층마다 등급별 고유 전문가 수
    s=Q.seq(i,H,2*H); K,sw=Q.replay(Q.prof([x for x in range(C) if x!=i],0,H),s,5,prompt=Q.seq(i,0,H)); out={}
    for k in (1,2,3,4):
        T=len(s)-k+1; a=np.stack([s[t:t+k].transpose(1,0,2).reshape(L,-1) for t in range(T)]); kk=np.stack([K[t:t+k].transpose(1,0,2).reshape(L,-1) for t in range(T)]).astype(int)
        o=np.argsort(a,2,kind="stable"); a2=np.take_along_axis(a,o,2); k2=np.take_along_axis(kk,o,2); k2[:,:,1:][a2[:,:,1:]==a2[:,:,:-1]]=-1
        out[k]=np.stack([(k2==q).sum(2) for q in range(4)])        # [4, T, L]
    n=[(K==q).sum() for q in (1,2,3)]; return i,out,np.array(n)/sum(n),sw.mean(),(K>0).mean()
tri=lambda r,a,m,b:r.triangular(a,m,b)
def sample(r,eng):
    e1=eng==1
    return dict(ep=tri(r,.40,.58,.70),ev=tri(r,.55,.65,.80),em=tri(r,.35,.55,.70),eg=tri(r,.55,.65,.80),
        fnv=tri(r,2,4,8) if e1 else tri(r,1,2,4), fmi=tri(r,8,15,25) if e1 else tri(r,1.5,3,6), ftt=tri(r,10,22,40) if e1 else tri(r,3,8,20),
        sd=tri(r,10,14,20), intra=tri(r,8,15,30) if e1 else tri(r,5,8,15), inter=tri(r,4,7,15) if e1 else tri(r,3,5,10),
        jit=tri(r,0,5,20), tok=tri(r,.2,.5,1.) if e1 else tri(r,.15,.3,.6),
        r0=tri(r,55,67.5,80), r1=tri(r,38,44.6,52), r2=tri(r,38,44.6,52), disc=tri(r,.75,.9,1.))
D0=Q.D
DSETS=lambda d:(d,d[:2],d[1:],d[1:2])           # dense를 맡길 장치: 4장, p150a+V100, V100+MI50 2장, V100만
DSN=("4장","p150a+V100","V100+MI50x2","V100")
def run_text(a):
    (i,cnt,u,swm,hit),PS=a
    return i,hit,[np.array([one(p,cnt,u,swm,i) for p in ps]) for ps in PS]
def one(p,cnt,u,swm,i,parts=False):          # p의 선택 키: cpufix(ms), ovl, hide, moest -> 지연 줄이기 실험용
    bw={"p150a":512*p["ep"],"V100":900*p["ev"],"MI50":1024*p["em"],"4060Ti":288*p["eg"],"2070S":448*p["eg"]}
    D=[(n,bw[n],c) for n,_,c in D0]; f={"p150a":p["ftt"],"MI50":p["fmi"]}; fd=lambda n:f.get(n,p["fnv"])
    need=(Q.TOT-Q.nT)*Q.g*Q.QB+Q.nM*Q.g*Q.QB
    al=M.alloc(D,[Q.nA*Q.g*Q.HB,(Q.nS-Q.nA)*Q.g*Q.warm,Q.nM*Q.g*Q.warm],u,[Q.HB,Q.warm,Q.warm],min(88/need,1),min(120/need,1),1.)
    if al is None: return [np.nan]*6
    P,_=M.pool((p["r0"],p["r1"],p["r2"])); sc=M.P35*Q.QB/4.25; sA=M.P35*Q.HB/4.25; sm=sc
    lead=D[:4]; dense,dj=min((8.21/sum(d[1] for d in o)*1e3+L*p["sd"]*max(fd(d[0]) for d in o)/1e3,j) for j,o in enumerate(DSETS(lead)) if p.get("dset",j)==j)
    fmoe=p.get("moest",3)*max(fd(d[0]) for d in D)/1e3; cf=p.get("cpufix",.05)
    leg1=max(p["inter"]-p["intra"],0) if p.get("ovl") else p["inter"]; leg2=p["inter"]*(1-p.get("hide",0))
    lay=(p["intra"]+leg1+leg2+p["jit"])/1e3
    def st(k):
        c=cnt[k]; hot=(c[1][...,None]*al[0]*sA+c[2][...,None]*al[1]*sm+c[3][...,None]*al[2]*sm).max(-1)+fmoe
        cd=np.where(c[0]>0,c[0]*sc/P+cf,0)
        if parts and k==1:
            hb=hot-fmoe; ex=np.maximum(hot,cd)-hot; o=[d for j,d in enumerate(DSETS(lead)) if j==dj][0]
            return dict(dense_bw=8.21/sum(d[1] for d in o)*1e3,dense_fix=L*p["sd"]*max(fd(d[0]) for d in o)/1e3,moe_gpu_bw=hb.sum(1).mean(),
                        moe_fix=L*fmoe,cpu_over=ex.sum(1).mean(),intra=L*p["intra"]/1e3,inter=L*(leg1+leg2)/1e3,jitter=L*p["jit"]/1e3,token=p["tok"],swap=swm*sc/P)
        return (dense*(1+.03*(k-1))+np.maximum(hot,cd).sum(1)+L*lay+p["tok"]).mean()
    if parts: return st(1)
    swms=swm*sc/P; s1=st(1); base=1000/(s1+swms); bp=512*p["ep"]; B0=sum(d[1] for d in lead); best=base
    for k in (1,2,3):
        t=1+sum(np.prod([q*p["disc"] for q in P0[i][:j+1]]) for j in range(k)); uq=128*(1-(1-3/128)**k)
        dc=(578+66*k)/bp+3*uq*M.P35*Q.HB/4.25/bp+1324/B0+(3*(p["sd"]+3)+k)*p["ftt"]/1e3
        dc*=1-p.get("dchide",0)*np.prod([q*p["disc"] for q in P0[i][:k]])*P0[i][min(k,3)]*p["disc"]   # 초안을 검증과 겹침(상한): 검증 중에 MTP를 k+1번째까지 이어 그려 두고, 전부 수락되고 보너스 토큰까지 맞을 때만 그 초안을 쓴다
        best=max(best,1000*t/(st(k+1)+dc+swms*t))
    return base,best,s1,L*lay*1+L*fmoe,dense,dj
if __name__=="__main__":
    PS=[[sample(r,e) for _ in range(NS)] for e,r in ((1,np.random.default_rng(11)),(2,np.random.default_rng(12)))]
    with ProcessPoolExecutor(4) as ex: CN=list(ex.map(counts,range(C)))
    with ProcessPoolExecutor(4) as ex: RES=sorted(ex.map(run_text,[(c,PS) for c in CN]),key=lambda x:x[0])
    G={"대화":["en_chat"],"영어 글":["english","en_tuff"],"한국어":["korean","ko_wiki2","ko_homelab"],"수학":["en_math"],"코드":["code","py_argparse","c_redis","ts_vscode","py_tuff"]}
    pc=lambda x:"%.0f / %.0f / %.0f"%tuple(np.nanpercentile(x,[10,50,90]))
    rank=lambda x:np.argsort(np.argsort(x))
    for e in (0,1):
        print(f"\n엔진 E{e+1} ({'커널 실행형 첫 엔진' if e==0 else '영속 커널 목표'}), 표본 {NS}, P10 / P50 / P90 t/s")
        print("묶음 | DSpark 없음 | DSpark | 고정비 ms | dense ms")
        for g,ns in list(G.items())+[("12개 평균",NAMES)]:
            X=np.mean([RES[i][2][e] for i,n in enumerate(NAMES) if n in ns],0)
            print(f"{g:8s} | {pc(X[:,0])} | {pc(X[:,1])} | {np.nanmedian(X[:,3]):.1f} | {np.nanmedian(X[:,4]):.1f}")
        X=np.mean([r[2][e] for r in RES],0); ok=~np.isnan(X[:,0]); print("배치 실패 표본",(~ok).sum(),"| dense 장치 선택:",", ".join(f"{DSN[j]} {np.mean(RES[0][2][e][:,5]==j):.0%}" for j in range(4)))
        keys=list(PS[e][0]); cor={k:np.corrcoef(rank(np.array([PS[e][j][k] for j in range(NS)])[ok]),rank(X[ok,0]))[0,1] for k in keys}
        print("영향 큰 가정 (DSpark 없음과의 순위 상관):"," ".join(f"{k} {v:+.2f}" for k,v in sorted(cor.items(),key=lambda x:-abs(x[1]))[:8]))
