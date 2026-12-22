# 실제 라우팅 기록(tuff results/ds_routes.npz, 1017)을 재생해 적중률과 속도를 다시 계산한다.
# 무작위 분포와 보간 적중률 대신 층마다 실제 미스 수를 쓴다. 이동 영역은 감쇠 빈도 + 토큰당 교체 상한.
# 사용: python replay.py ds_routes.npz 1|2(단계) [이동 비율]
import sys, os, numpy as np
QB=float(os.environ.get("QB",3.25)); HB=float(os.environ.get("HB",4.25))   # 전문가 비트: 콜드/웜, 상위 10%(FITQ 비교용)
path,stage=sys.argv[1],int(sys.argv[2]); mvf=float(sys.argv[3]) if len(sys.argv)>3 else .30; sys.argv=["x","none"]
sys.path.insert(0,__file__.replace("\\","/").rsplit("/",1)[0]); import mi50x2 as M
R=np.load(path)["routes"].astype(int); L,E=40,384; DN=["en","ko","code"]; TOT=L*E
warm=QB if stage==2 else 4.25; full=M.TOT/4.25; D,dn,B0=M.dev(.55,7.,2,True,False,1.); V=sum(x[2] for x in D)
g=full/TOT; mGB=min(mvf*V,V-(.1*M.TOT if stage==2 else 0)-1); nA=int(.1*TOT) if stage==2 else 0; nM=int(mGB/(g*warm)); nT=nA+int((V-nA*g*HB)/(g*warm)); nS=nT-nM
P,_=M.pool(M.BASE); sc=M.P35*QB/4.25; sA=M.P35*HB/4.25; sm=M.P35*warm/4.25
G=(np.arange(L)[:,None]*E)                                   # 층별 전문가 -> 전역 번호
def seq(d,a,b): return (R[:,d,a:b,:]+G[:,None]).transpose(1,0,2)  # [토큰, 층, 6]
def prof(ds,a=0,b=512):                                      # 도메인마다 같은 비중
    c=np.zeros(TOT)
    for d in ds: c+=np.bincount(seq(d,a,b).ravel(),minlength=TOT)
    return c+np.random.default_rng(0).random(TOT)*1e-3
def replay(pf,s,swaps,hl=96,prompt=None):              # prompt: 프리필 때 본 토큰으로 이동 영역을 한 번에 채움
    order=np.argsort(-pf); kind=np.zeros(TOT,np.int8); kind[order[:nA]]=1; kind[order[nA:nS]]=2; kind[order[nS:nT]]=3   # 0 램 1 FP4 2 정적 3 이동
    sco=pf/pf.sum()*240*hl/np.log(2)*.5; dec=.5**(1/hl)
    if prompt is not None:
        c=np.bincount(prompt.ravel(),minlength=TOT)+pf/pf.max()*.5; c[(kind==1)|(kind==2)]=-1; kind[kind==3]=0; kind[np.argsort(-c)[:nM]]=3; sco=sco*.3+c.clip(0)*.7
    K=np.zeros((len(s),L,6),np.int8); sw=np.zeros(len(s))
    for t in range(len(s)):
        r=s[t]; K[t]=kind[r]; sco*=dec; sco[r.ravel()]+=1
        if swaps:
            cand=r.ravel()[K[t].ravel()==0]; cand=cand[np.argsort(-sco[cand])][:swaps]; mv=np.flatnonzero(kind==3); mv=mv[np.argsort(sco[mv])[:len(cand)]]
            for c,o in zip(cand,mv):
                if sco[c]>1.25*sco[o]: kind[c]=3; kind[o]=0; sw[t]+=1
    return K,sw
def speed(K,sw,s,dm,sync=9.,disc=.9):
    n=[(K==k).sum() for k in (1,2,3)]; h=sum(n); u=np.array(n)/h; szA=nA*g*HB; need=(TOT-nT)*g*QB+nM*g*QB; assert need<=208,need
    if stage==1: u=np.array([.0,u[1],u[2]])
    al=M.alloc(D,[szA,(nS-nA)*g*warm,mGB],u,[4.25,warm,warm],min(88/need,1),min(120/need,1),1.)
    if al is None: raise SystemExit("배치 불가: 이동 행의 절반쯤을 팔로워 GPU 20GB가 맡아야 한다. 이동 비율을 줄일 것")
    def st(k):
        T=len(s)-k+1; tot=np.zeros(T)
        for t in range(T):
            a=s[t:t+k].transpose(1,0,2).reshape(L,-1); kk=K[t:t+k].transpose(1,0,2).reshape(L,-1)
            if k>1:                                            # 층마다 토큰끼리 겹친 전문가는 한 번만
                i=np.argsort(a,1,kind="stable"); a2=np.take_along_axis(a,i,1); kk=np.take_along_axis(kk,i,1).copy(); kk[:,1:][a2[:,1:]==a2[:,:-1]]=-1
            c=[(kk==q).sum(1) for q in (0,1,2,3)]
            hot=(c[1][:,None]*al[0]*sA+c[2][:,None]*al[1]*sm+c[3][:,None]*al[2]*sm).max(1); cd=np.where(c[0]>0,c[0]*sc/P+.05,0); tot[t]=np.maximum(hot,cd).sum()
        return dn*(1+.03*(k-1))+tot+sync
    swms=sw.mean()*sc/P; s1=st(1)+swms; base=1000/s1.mean(); best=(0,0)
    for k in range(1,4):
        t=1+sum(np.prod([p*disc for p in M.P0[dm][:i+1]]) for i in range(k)); uq=128*(1-(1-3/128)**k); dc=(578+66*k)/297+3*uq*M.P35/297+1324/B0
        best=max(best,(1000*t/(st(k+1).mean()+dc+swms*t),k))
    return base,1000/np.percentile(s1,95),best
if __name__=="__main__":
    print(f"{stage}단계: VRAM 전문가 {nT}개({nT/TOT:.1%}), 정적 {nS}, 이동 {nM}")
    alln=lambda d:[0,1,2]; new=lambda d:[x for x in range(3) if x!=d]
    for name,pick,pl,swaps in (("프로필에 있는 글",alln,0,5),("새 주제, 교체 없음",new,0,0),("새 주제, 교체 5",new,0,5),("새 주제, 프롬프트 128토큰 후 교체 5",new,128,5),("새 주제, 프롬프트 512토큰 후 교체 5",new,512,5)):
        o=[]
        for d in range(3):
            s=seq(d,512,1024); K,sw=replay(prof(pick(d)),s,swaps,prompt=seq(d,512-pl,512) if pl else None); b,p95,(ds,k)=speed(K,sw,s,DN[d]); o.append(((K>0).mean(),b,p95,ds,k))
        print(f"{name:26s} | 적중 "+"/".join(f"{x[0]:.0%}" for x in o)+" | "+" / ".join(f"{x[1]:.1f}" for x in o)+" | 느린 5% "+"/".join(f"{x[2]:.0f}" for x in o)+" | DSpark "+" / ".join(f"{x[3]:.1f}({x[4]})" for x in o),flush=True)
