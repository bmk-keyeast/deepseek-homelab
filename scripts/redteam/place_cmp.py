# 콜드 전문가 램 배치 비교: 통째 배치(무작위 / 핫한 순서로 DDR4 먼저) vs 행 분할(대역폭 비율), DDR3 실클럭이 계획과 다를 때
# 최상 시나리오, MTP 없음. 층 시간 = max(GPU 적중분, 가장 늦은 CPU 풀 + FIX). 출력: t/s 영/한/코드, 미스 층의 CPU 시간 p50/p99(µs)
exec(open("mtp.py").read().split("res = {}")[0])
P = pools(ddr4=True) + [(67.5, 0)]            # 리더 CPU2 DDR4, 팔로워 소켓1·2 DDR3, 리더 CPU1
SYNC, DN, U = 5.5, d1, UM[1]
gb = sum(x[1] for x in g) * 1e9
cap = np.array([x[1] for x in P], float)       # 풀 용량(GB)
XS2, TOT = XS + [1.0], 15360 * EB / 1e9
def hit2(s, d): return float(np.interp(s, XS2, HIT[d] + [1.0]))

def run(dm, mode, real=None, replan=False, N=300):
    nom = np.array([x[0] for x in P]) * 1e9
    act = nom if real is None else np.array(real) * 1e9
    h = hit(share, dm)
    if mode == "random":
        pw = cap / cap.sum()
    elif mode == "hot":                           # 핫한 순서: VRAM → DDR4(풀 0, 3) → DDR3(풀 1, 2)
        s4 = share + (cap[0] + cap[3]) / TOT
        f4 = (hit2(s4, dm) - h) / (1 - h)
        pw = np.array([f4 * cap[0], (1 - f4) / 2, (1 - f4) / 2, f4 * cap[3]]) / np.array([cap[0] + cap[3], 1, 1, cap[0] + cap[3]]).clip(1e-9)
        pw /= pw.sum()
    frac = (act if replan else nom) / (act if replan else nom).sum()                        # 행 분할 비율은 계획(측정) 대역폭으로
    tot, cpu = [], []
    for _ in range(N):
        t = 0.0
        for _l in range(L):
            k = int(U) + (rng.random() < U - int(U))
            hm = rng.random(k) < h; nh, nc = hm.sum(), k - hm.sum()
            tg = nh * EB / gb
            if nc == 0: tc = 0.0
            elif mode == "row": tc = (nc * EB * frac / act).max() + FIX
            else: tc = (np.bincount(rng.choice(len(P), nc, p=pw), minlength=len(P)) * EB / act).max() + FIX
            if nc: cpu.append(tc * 1e6)
            t += max(tg, tc)
        tot.append(t)
    return 1000 / (DN + np.mean(tot) * 1e3 + SYNC), np.percentile(cpu, 50), np.percentile(cpu, 99)

d3 = lambda c: [P[0][0], 39 * c / 1866, 39 * c / 1866, P[3][0]]
for lab, kw in [("통째, 무작위(용량 비율)", dict(mode="random")),
                ("통째, 핫한 순서(DDR4 먼저)", dict(mode="hot")),
                ("행 분할(대역폭 비율)", dict(mode="row")),
                ("행 분할, DDR3 실제 1600인데 1866으로 계획", dict(mode="row", real=d3(1600))),
                ("행 분할, DDR3 실제 1333인데 1866으로 계획", dict(mode="row", real=d3(1333))),
                ("행 분할, DDR3 1333, 실측으로 비율 재계획", dict(mode="row", real=d3(1333), replan=True))]:
    r = [run(dm, **kw) for dm in ("en", "ko", "code")]
    print(f"  {lab:34s} " + " / ".join(f"{x[0]:5.1f}" for x in r) + f"   미스 층 CPU p50 {r[0][1]:4.0f}µs p99 {r[0][2]:4.0f}µs", flush=True)
