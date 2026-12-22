import numpy as np
rng = np.random.default_rng(0)
L, K, EB = 40, 6, 18.8e6      # layers, experts/token/layer, bytes per FP4 expert
# GPU: (name, eff GB/s, expert capacity weight, node)
GPU = [("p150a", 512*.43, 24, 0), ("V100", 900*.6, 13, 0), ("MI50#1", 1024*.55, 13, 0), ("MI50#2", 1024*.55, 13, 0),
       ("4060Ti", 288*.6, 14, 1), ("2070S", 448*.6, 6, 1), ("MI50#3", 1024*.55, 14, 1)]
# CPU pools: (name, eff GB/s, cold share)
POOL = [("HR630X CPU2", 45, 56), ("T8D S1", 39, 60), ("T8D S2", 39, 60)]
gb = np.array([g[1] for g in GPU]) * 1e9; gw = np.array([g[2] for g in GPU], float); gw /= gw.sum()
gnode = np.array([g[3] for g in GPU])
pb = np.array([p[1] for p in POOL]) * 1e9; pw = np.array([p[2] for p in POOL], float); pw /= pw.sum()
FIX = 2.0e-3 / L   # doc: node RT 1.2ms + copy 0.8ms per token, spread per layer

def run(h, N=4000, shard_gpu=False, shard_cpu=False):
    tok_doc, tok_mc = [], []
    for _ in range(N):
        tl, gsum, csum = 0.0, 0.0, 0.0
        for _l in range(L):
            hit = rng.random(K) < h
            nh, nc = hit.sum(), K - hit.sum()
            if shard_gpu:   # each hot expert split over the GPUs of its node by bandwidth
                node = rng.choice(2, nh, p=[gw[gnode == 0].sum(), gw[gnode == 1].sum()])
                tg = max([(node == n).sum() * EB / gb[gnode == n].sum() for n in (0, 1)] + [0])
            else:
                where = rng.choice(len(GPU), nh, p=gw)
                tg = max([(np.bincount(where, minlength=len(GPU)) * EB / gb).max()] + [0])
            if nc == 0:
                tc = 0.0
            elif shard_cpu:  # every cold expert split by rows over all 3 pools
                tc = nc * EB / pb.sum() + FIX
            else:
                where = rng.choice(len(POOL), nc, p=pw)
                tc = (np.bincount(where, minlength=len(POOL)) * EB / pb).max() + FIX
            tl += max(tg, tc); gsum += tg; csum += tc
        tok_mc.append(tl)
    # doc-style token-level formula
    doc = max(h * K * L * EB / gb.sum(), (1 - h) * K * L * EB / 80e9 + 2.0e-3)
    return doc, np.mean(tok_mc), np.percentile(tok_mc, 95)

def tps(dense, exp, sync): return 1 / (dense + exp + sync)

print("hit | doc-formula ms | per-layer MC ms (p95) | +shard gpu&cpu ms")
for h in (0.96, 0.94, 0.915, 0.89, 0.85, 0.79):
    d, m, p95 = run(h, 1500)
    _, s, _ = run(h, 1500, True, True)
    print(f"{h:.3f} | {d*1e3:5.2f} | {m*1e3:5.2f} ({p95*1e3:5.2f}) | {s*1e3:5.2f}")
