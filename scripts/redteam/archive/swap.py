import numpy as np
rng = np.random.default_rng(1)
L, K, EB = 40, 6, 18.8e6
FIX = 2.0e-3 / L
# measured hit (mixed profile + 5 copies) vs VRAM share
XS = [0, .25, .33, .46, .55]
HIT = {"en": [0, .775, .848, .927, .958], "ko": [0, .872, .914, .959, .977], "code": [0, .701, .785, .889, .939]}
def hit(share, d): return float(np.interp(share, XS, HIT[d]))
MI = 1024 * .55
def gpus(f2070="2070S", f4060="4060Ti", cache4060=True):
    g = [("p150a", 512*.43, 24), ("V100", 900*.6, 13), ("MI50#1", MI, 13), ("MI50#2", MI, 13), ("MI50#3", MI, 14)]
    g.append(("MI50x", MI, 14) if f2070 == "MI50" else ("2070S", 448*.6, 6))
    if f4060 == "MI50": g.append(("MI50y", MI, 14))
    elif cache4060: g.append(("4060Ti", 288*.6, 14))
    return g
def pools(ddr4=False, ddr3=39):
    return [(45*1.5 if ddr4 else 45, 88 if ddr4 else 56), (ddr3, 60), (ddr3, 60)]
def run(G, P, h, shard, N=800):
    gb = np.array([x[1] for x in G]) * 1e9; gw = np.array([x[2] for x in G], float); gw /= gw.sum()
    pb = np.array([x[0] for x in P]) * 1e9; pw = np.array([x[1] for x in P], float); pw /= pw.sum()
    tot = []
    for _ in range(N):
        t = 0.0
        for _l in range(L):
            hm = rng.random(K) < h; nh, nc = hm.sum(), K - hm.sum()
            tg = nh * EB / gb.sum() if shard else (np.bincount(rng.choice(len(G), nh, p=gw), minlength=len(G)) * EB / gb).max() if nh else 0
            if nc == 0: tc = 0
            elif shard: tc = nc * EB / pb.sum() + FIX
            else: tc = (np.bincount(rng.choice(len(P), nc, p=pw), minlength=len(P)) * EB / pb).max() + FIX
            t += max(tg, tc)
        tot.append(t)
    return np.mean(tot)
def cfg(name, G, P, vram, shard, dense=3.9, sync=9.0):
    share = vram * 1e9 / EB / 15360
    r = []
    for d in ("en", "ko", "code"):
        e = run(G, P, hit(share, d), shard) * 1e3
        r.append(1000 / (dense + e + sync))
    print(f"{name:44s} VRAM전문가 {share*100:4.1f}%  " + " / ".join(f"{x:4.1f}" for x in r))
for shard in (False, True):
    print("== 샤딩", "있음" if shard else "없음", "(동기화 9ms, dense 3.9ms)")
    cfg("현재", gpus(), pools(), 100, shard)
    cfg("4060Ti 캐시에서 제외", gpus(cache4060=False), pools(), 86, shard)
    cfg("2070S→MI50", gpus("MI50"), pools(), 108, shard)
    cfg("2070S·4060Ti→MI50", gpus("MI50", "MI50"), pools(), 108, shard)
    cfg("DDR4 16GB×2 추가", gpus(), pools(ddr4=True), 100, shard)
    cfg("2070S→MI50 + DDR4×2", gpus("MI50"), pools(ddr4=True), 108, shard)
    cfg("2070S·4060Ti→MI50 + DDR4×2", gpus("MI50", "MI50"), pools(ddr4=True), 108, shard)
print("== 동기화 6ms, 샤딩 있음")
cfg("현재", gpus(), pools(), 100, True, sync=6.0)
cfg("2070S·4060Ti→MI50", gpus("MI50", "MI50"), pools(), 108, True, sync=6.0)
