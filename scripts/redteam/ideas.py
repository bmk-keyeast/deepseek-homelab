# 큰 폭 상승 아이디어: CPU1 램 풀, 콜드 저비트, 캐시 인지 라우팅 — 중간/최상 × MTP 없음 / DMTP
exec(open("mtp.py").read().split("res = {}")[0])

def run_v(G_, P, h, shard, U, cold=1.0, N=200):
    gb = np.array([x[1] for x in G_]) * 1e9
    pb = np.array([x[0] for x in P]) * 1e9
    lo, fr = int(U), U - int(U); tot = []
    for _ in range(N):
        t = 0.0
        for _l in range(L):
            k = lo + (rng.random() < fr)
            hm = rng.random(k) < h; nh, nc = hm.sum(), k - hm.sum()
            tg = nh * EB / gb.sum()
            tc = 0 if nc == 0 else nc * EB * cold / pb.sum() + FIX
            t += max(tg, tc)
        tot.append(t)
    return np.mean(tot) * 1e3

BASE = {"중간": (d1, 9.0, pools(), .90, 1.10, 45), "최상": (d1, 5.5, pools(ddr4=True), 1.0, 1.20, 67.5)}
VAR = [("기준", 0, 1.0, 0.0), ("+CPU1 램 풀", 1, 1.0, 0.0), ("+콜드 2.25비트", 0, 2.25 / 4.25, 0.0),
       ("+캐시 인지 라우팅(미스 -50%)", 0, 1.0, .5), ("셋 다", 1, 2.25 / 4.25, .5)]
for sc, (dn, sy, P, disc, up, c1) in BASE.items():
    for name, use1, cold, avoid in VAR:
        PP = P + ([(c1, 0)] if use1 else [])
        out = []
        for dm in ("en", "ko", "code"):
            h0 = hit(share, dm); h = h0 + (1 - h0) * avoid
            st = lambda m: dn * (1 + .03 * (m - 1)) + run_v(g, PP, h, True, UM[m], cold) + sy
            s1 = st(1); base = 1000 / s1
            best = (base, 0)
            for dd in range(1, 7):
                tau = min(4.3, 1 + (1 + (tps_step(P0[dm], dd) - 1) * disc - 1) * up)
                best = max(best, (1000 * tau / (st(dd + 1) + draft_cost("dmtp", dd)), dd))
            out.append((base, best))
        print(f"{sc} {name:28s} 없음 " + " / ".join(f"{b:5.1f}" for b, _ in out) + " | DMTP " + " / ".join(f"{x[0]:5.1f}({x[1]})" for _, x in out), flush=True)
