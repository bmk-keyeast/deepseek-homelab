# 지연 예산과 줄이기 실험. mc1214.py 위에서 돈다 (2단계, 1214 기록 12개 글, 새 주제 + 프롬프트 선적재)
# 사용: python lat_budget.py budget|levers 기록.npz ...
import sys, os, numpy as np
from concurrent.futures import ProcessPoolExecutor
MODE=os.environ.get("LB_MODE") or (sys.argv[1] if len(sys.argv)>1 and not sys.argv[1].endswith(".npz") else "budget"); os.environ["LB_MODE"]=MODE   # 워커는 환경 변수로 받는다(replay.py가 sys.argv를 바꾼다)
F=[a for a in sys.argv[1:] if a.endswith(".npz")]
if F: os.environ["MC_FILES"]="|".join(F)
sys.argv=["mc1214.py"]; sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
import mc1214 as X
NS=30
MID=lambda e:{k:float(np.median([v[k] for v in [X.sample(np.random.default_rng(s),e) for s in range(400)]])) for k in X.sample(np.random.default_rng(0),e)}
def budget_text(c):
    i,cnt,u,swm,hit=c; return [X.one(MID(e),cnt,u,swm,i,parts=True) for e in (1,2)]
LEV=[("기준",{},()),
 ("dense 융합 14→6단계",dict(sd=6),()),
 ("MI50 영속 커널 (E1에서)",dict(fmi=("E2",)),(1,)),
 ("p150a 상주 커널 (E1에서)",dict(ftt=("E2",)),(1,)),
 ("노드 간 1구간을 노드 안 밀어넣기와 겹침",dict(ovl=1),()),
 ("되돌아오는 구간을 공유 전문가 계산 뒤에 숨김 70%",dict(hide=.7),()),
 ("CPU 레인 고정비 50→15µs",dict(cpufix=.015),()),
 ("지터 억제 (0~2~5µs)",dict(jit=2.),()),
 ("MoE 단계 3→2 (gate·up·down 융합)",dict(moest=2),()),
 ("노드 안 왕복 절반",dict(intra=.5),()),
 ("전부",dict(sd=6,fmi=("E2",),ftt=("E2",),ovl=1,hide=.7,cpufix=.015,jit=2.,moest=2),())]
P150=[("기준 (p150a 대역폭 40~58~70%)",{},()),
 ("p150a 대역폭 75~85~90% (Wormhole 실측 83~90%)",dict(ep=("tri",.75,.85,.90)),()),
 ("+ p150a 상주 커널 고정비 1.5~3~8µs",dict(ep=("tri",.75,.85,.90),ftt=("tri",1.5,3,8)),(2,)),
 ("+ 같음, dense 4장 강제",dict(ep=("tri",.75,.85,.90),ftt=("tri",1.5,3,8),dset=0),(2,)),
 ("+ 같음, dense V100+MI50 강제",dict(ep=("tri",.75,.85,.90),ftt=("tri",1.5,3,8),dset=2),(2,)),
 ("p150a 85% + 초안을 검증과 겹침",dict(ep=("tri",.75,.85,.90),dchide=1),()),
 ("p150a 85% + 상주 커널 + 초안 겹침",dict(ep=("tri",.75,.85,.90),ftt=("tri",1.5,3,8),dchide=1),(2,)),
 ("위 + 지연 줄이기 전부",dict(ep=("tri",.75,.85,.90),ftt=("tri",1.5,3,8),dchide=1,sd=6,ovl=1,hide=.7,cpufix=.015,jit=2.,moest=2),(2,))]
if MODE=="p150": LEV=P150
def apply(p,mod,e2,j=0):
    q=dict(p)
    for k,v in mod.items():
        if isinstance(v,tuple) and v and v[0]=="tri": q[k]=np.random.default_rng(7000+j*31+len(k)).triangular(*v[1:])
        elif isinstance(v,tuple): q[k]=e2[k]
        elif k=="intra": q[k]=p[k]*v
        else: q[k]=v
    return q
def lever_text(c):
    i,cnt,u,swm,hit=c; out=[]
    for e in (1,2):
        P=[X.sample(np.random.default_rng(100+j),e) for j in range(NS)]; P2=[X.sample(np.random.default_rng(100+j),2) for j in range(NS)]
        out.append([[X.one(apply(p,m,p2,j),cnt,u,swm,i)[:2] for j,(p,p2) in enumerate(zip(P,P2))] if (not only or e in only) else None for _,m,only in LEV])
    return out
if __name__=="__main__":
    with ProcessPoolExecutor(4) as ex: CN=list(ex.map(X.counts,range(X.C)))
    if MODE=="budget":
        with ProcessPoolExecutor(4) as ex: B=list(ex.map(budget_text,CN))
        for e in (0,1):
            d={k:np.mean([b[e][k] for b in B]) for k in B[0][e]}; tot=sum(d.values())
            print(f"\nE{e+1} 가정 중앙값, 12개 글 평균, DSpark 없음: 토큰당 {tot:.2f}ms = {1000/tot:.1f} t/s")
            for k,v in sorted(d.items(),key=lambda x:-x[1]): print(f"  {k:11s} {v:6.2f}ms {v/tot:5.1%}")
    else:
        with ProcessPoolExecutor(4) as ex: R=list(ex.map(lever_text,CN))
        for e in (0,1):
            print(f"\nE{e+1}: 표본 {NS}, 12개 글 평균 P50 (DSpark 없음 / DSpark), 기준 대비")
            base=None
            for j,(name,_,only) in enumerate(LEV):
                if only and e+1 not in only: continue
                A=np.mean([np.array(r[e][j]) for r in R],0); m=np.nanmedian(A,0)
                if base is None: base=m
                print(f"  {name:34s} {m[0]:5.1f} / {m[1]:5.1f}  ({m[0]/base[0]-1:+.0%} / {m[1]/base[1]-1:+.0%})")
