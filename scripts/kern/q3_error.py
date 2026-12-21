# 1214 실제 전문가 표본으로 저비트 형식의 가중치 오차를 잰다 (HF range 읽기 약 15MB, 약 2분)
import json,urllib.request,struct,numpy as np,time
B="https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash-1214/resolve/main/"
def get(f,a,b): return urllib.request.urlopen(urllib.request.Request(B+f,headers={"Range":f"bytes={a}-{b}"}),timeout=60).read()
W=json.loads(urllib.request.urlopen(B+"model.safetensors.index.json",timeout=60).read())["weight_map"]
T=np.array([0,.5,1,1.5,2,3,4,6,0,-.5,-1,-1.5,-2,-3,-4,-6],np.float32)
R=np.random.default_rng(0); X=[];tag=[]
for L in (3,20,37):
    f=W[f"layers.{L}.ffn.experts.0.w1.weight"]; n=struct.unpack("<Q",get(f,0,7))[0]; h=json.loads(get(f,8,7+n)); o=8+n
    for e in (0,97,211):
        for w in ("w1","w2","w3"):
            k=f"layers.{L}.ffn.experts.{e}.{w}"; a=h[k+".weight"]; s=h[k+".scale"]; r,c=a["shape"]; g=s["shape"][1]
            r0=int(R.integers(0,r-128)); o1=o+a["data_offsets"][0]; o2=o+s["data_offsets"][0]
            q=np.frombuffer(get(f,o1+r0*c,o1+(r0+128)*c-1),np.uint8); sc=np.frombuffer(get(f,o2+r0*g,o2+(r0+128)*g-1),np.uint8)
            v=np.stack([T[q&15],T[q>>4]],-1).reshape(-1,32)*np.exp2(sc.astype(np.float32)-127)[:,None]
            X.append(v); tag+= [(L,e,w)]*len(v)
X=np.concatenate(X); E=(X**2).sum(1); print("groups",X.shape,"zero frac",(X==0).mean().round(4))
rms=np.sqrt(E/32)+1e-30; Y=(X/rms[:,None]).astype(np.float32); w=E/E.sum()
def q(Y,lv,scales):                       # 그룹마다 최적 스케일(로그 격자), 스케일 1바이트로 표현 가능
    lv=np.sort(lv); best=np.full(len(Y),1e9,np.float32); bi=np.zeros(len(Y),int); mid=(lv[1:]+lv[:-1])/2
    for i,s in enumerate(scales):
        d=((Y-lv[np.searchsorted(mid,Y/s)]*s)**2).sum(1); m=d<best; best[m]=d[m]; bi[m]=i
    return best,scales[bi]
def fit(lv,sym=True,it=12,sc=np.exp2(np.arange(-8,9)/8),sub=6000):
    j=R.choice(len(Y),sub,False); y=Y[j]; lv=np.array(lv,np.float32)
    for _ in range(it):
        _,s=q(y,lv,sc); lv=np.sort(lv); z=y/s[:,None]; k=np.searchsorted((lv[1:]+lv[:-1])/2,z); W2=np.broadcast_to((s**2)[:,None],z.shape)
        num=np.bincount(k.ravel(),(W2*z).ravel(),len(lv)); den=np.bincount(k.ravel(),W2.ravel(),len(lv)); lv=np.where(den>0,num/np.maximum(den,1e-9),lv)
        if sym: lv=(lv-lv[::-1])/2
    return lv.astype(np.float32)
sc=np.exp2(np.arange(-8,9)/8); res={}
def rep(n,lv):
    d,_=q(Y,lv,sc); r=float((d/32*w).sum()); res[n]=d/32; print(f"{n:32s} 상대오차 {r:.4f}  SNR {-10*np.log10(r):.1f}dB  표 {np.round(lv,3)}",flush=True); return r
g8=[-2.2,-1.4,-.8,-.25,.25,.8,1.4,2.2]
rep("3.25b 균등 int3(-4..3)",np.arange(-4,4)*.55); L8=fit(g8); rep("3.25b 표 8칸 대칭",L8)
rep("3.25b 정수 표 1,3,5,9",np.array([-9,-5,-3,-1,1,3,5,9],np.float32)/3.8)
rep("3.25b FP4 부분집합 1,3,6,12",np.array([-12,-6,-3,-1,1,3,6,12],np.float32)/5.0)
L7=fit([-2.2,-1.3,-.6,0,.6,1.3,2.2]); rep("7칸(0 포함)",L7)
L6=fit([-1.9,-1.,-.3,.3,1.,1.9]); rep("2.83b 표 6칸(5개=13b)",L6)
L4=fit([-1.5,-.45,.45,1.5]); rep("2.25b 표 4칸",L4)
d=res["3.25b 표 8칸 대칭"]; t=np.array([f"{a}/{c}" for a,b,c in tag])
for u in sorted(set(t)): m=t==u; print(u,"SNR %.1f"%(-10*np.log10((d[m]*w[m]).sum()/w[m].sum())),end="  ")
print(); print("R-D 한계(가우시안) 2.84b %.1fdB 3.25b %.1fdB"%(6.02*2.84,6.02*3.25))
