exec(open("p150.py").read().split("for pe in")[0])
PE=.58; g=G(PE); d=dense(PE); VR=108
share=VR*1e9/EB/15360
gb=np.array([x[1] for x in g])*1e9
def docf(h): return max(h*K*L*EB/gb.sum(), (1-h)*K*L*EB/80e9+2e-3)
H53=dict(en=.951,ko=.973,code=.928)
fol=(1024*.55*2)  # follower dense-eligible: MI50#3,#4
dseq=2*7.3/((512*PE+540+MI*2+fol)/1000)
def row(n,mode,dn,sy,H=None,P=None):
    out=[]
    for k in ("en","ko","code"):
        h=H[k] if H else hit(share,k)
        e={"doc":lambda:docf(h),"mc":lambda:run(g,P or pools(),h,False),"sh":lambda:run(g,P or pools(),h,True)}[mode]()*1e3
        out.append((e,1000/(dn+e+sy)))
    print(f"{n:30s} dense {dn:.2f} sync {sy:4.1f} | "+" | ".join(f"e{e:5.2f} {t:4.1f}" for e,t in out))
print("share",round(share*100,1),"dense",round(d,2),"dseq",round(dseq,2))
row("S1 FP4 용량","doc",3.5,6)
row("S2 층별 배리어","mc",3.5,6)
row("S3 +sync9 dense실효","mc",d,9)
row("S4 최악","mc",dseq,12)
row("M2 문서적중+배리어","mc",3.5,6,H53)
row("M 행샤딩 sync6","sh",d,6)
row("M+DDR4","sh",d,6,P=pools(ddr4=True))
row("M sync9","sh",d,9)
