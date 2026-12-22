# 여러 글의 라우팅 기록을 재생한다. "새 주제"는 자기 글을 뺀 나머지 글 전부로 프로필을 만든다.
# 사용: python replay_multi.py 기록1.npz [기록2.npz ...]   (2단계 구성, 이동 30%, 동기화 9ms)
import sys, os, numpy as np
from concurrent.futures import ProcessPoolExecutor
FILES=[a for a in sys.argv[1:] if a.endswith(".npz")] or os.environ["REPLAY_FILES"].split("|"); os.environ["REPLAY_FILES"]="|".join(FILES)
sys.argv=["replay.py",FILES[0],"2",".30"]; sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
import replay as Q
Z=[np.load(f) for f in FILES]; Q.R=np.concatenate([z["routes"].astype(int) for z in Z],1); NAMES=[str(c) for z in Z for c in z["chunks"]]
N=np.concatenate([z["mtp_n"] for z in Z]); A=np.concatenate([z["mtp_acc"] for z in Z]); PPL=np.exp(np.concatenate([z["nll"] for z in Z])); H=Q.R.shape[2]//2
allp=[(A[:,k].sum()+1)/(N[:,k].sum()+2) for k in range(4)]                       # 표본이 적은 뒤쪽 초안은 전체 평균 쪽으로 당김(가상 표본 10)
for i,n in enumerate(NAMES): Q.M.P0[n]=[(A[i,k]+10*allp[k])/(N[i,k]+10) for k in range(4)]
def job(a):
    i,mode=a; C=len(NAMES); s=Q.seq(i,H,2*H); ds=list(range(C)) if mode=="known" else [x for x in range(C) if x!=i]
    K,sw=Q.replay(Q.prof(ds,0,H),s,5,prompt=Q.seq(i,0,H) if mode=="new+prompt" else None); b,p95,(d,k)=Q.speed(K,sw,s,NAMES[i]); return i,mode,(K>0).mean(),b,d,k
if __name__=="__main__":
    M=("known","new","new+prompt"); r={}
    with ProcessPoolExecutor(4) as ex:
        for i,m,h,b,d,k in ex.map(job,[(i,m) for i in range(len(NAMES)) for m in M]): r[i,m]=(h,b,d,k)
    print("글 | 퍼플렉서티 | 초안1 수락 | "+" | ".join(f"{m}: 적중, 없음, DSpark" for m in M))
    for i,n in enumerate(NAMES): print(f"{n:11s} | {PPL[i]:5.2f} | {A[i,0]:.0f}/{N[i,0]:.0f} | "+" | ".join("%.0f%% %.1f %.1f(%d)"%(r[i,m][0]*100,*r[i,m][1:]) for m in M))
    for m in M: x=np.array([r[i,m][:3] for i in range(len(NAMES))]); print(f"{m:11s} 평균 적중 {x[:,0].mean():.1%} 없음 {x[:,1].mean():.1f} (최저 {x[:,1].min():.1f}) DSpark {x[:,2].mean():.1f} (최저 {x[:,2].min():.1f})")
