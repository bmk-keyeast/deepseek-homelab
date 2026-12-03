# 최악/중간/최상 × MTP 없음 / DSpark / DMTP(DSpark 첫 토큰 + DFlash2급 블록) 최종 TPS
# 검증 토큰 m개 → 층당 고유 전문가 U(m) (실측 1:6.0 2:9.7 3:12.8 4:15.6 6:20.6, 5·7은 보간/외삽)
exec(open("p150.py").read().split("for pe in")[0])
PE = .58; g = G(PE); d1 = dense(PE); share = 108e9 / EB / 15360
fol = 1024 * .55 * 2
dseq = 2 * 7.3 / ((512 * PE + 540 + MI * 2 + fol) / 1000)
UM = {1: 6.0, 2: 9.7, 3: 12.8, 4: 15.6, 5: 18.1, 6: 20.6, 7: 22.9}

def run_u(G_, P, h, shard, U, N=300):
    gb = np.array([x[1] for x in G_]) * 1e9; gw = np.array([x[2] for x in G_], float); gw /= gw.sum()
    pb = np.array([x[0] for x in P]) * 1e9; pw = np.array([x[1] for x in P], float); pw /= pw.sum()
    lo, fr = int(U), U - int(U); tot = []
    for _ in range(N):
        t = 0.0
        for _l in range(L):
            k = lo + (rng.random() < fr)
            hm = rng.random(k) < h; nh, nc = hm.sum(), k - hm.sum()
            if shard: tg = nh * EB / gb.sum()
            else: tg = (np.bincount(rng.choice(len(G_), nh, p=gw), minlength=len(G_)) * EB / gb).max() if nh else 0
            if nc == 0: tc = 0
            elif shard: tc = nc * EB / pb.sum() + FIX
            else: tc = (np.bincount(rng.choice(len(P), nc, p=pw), minlength=len(P)) * EB / pb).max() + FIX
            t += max(tg, tc)
        tot.append(t)
    return np.mean(tot) * 1e3

# DSpark greedy 실측 조건부 수락률 (초안 1..4), 5·6번째는 3·4번째 평균
P0 = {"en": [.525, .414, .455, .30], "ko": [.561, .45, .857, .60], "code": [.889, .83, .838, .87]}
for k in P0: P0[k] += [(P0[k][2] + P0[k][3]) / 2] * 2

def tps_step(p, dd):  # 토큰/스텝 (보너스 포함)
    s, c = 1.0, 1.0
    for i in range(dd): c *= p[i]; s += c
    return s

SC = {  # 이름: (샤딩, dense, 동기화, 풀, 샘플링 할인, DMTP 2번째 이후 배율)
    "최악": (False, dseq, 12.0, pools(), .80, 1.00),
    "중간": (True, d1, 9.0, pools(), .90, 1.10),
    "최상": (True, d1, 5.5, pools(ddr4=True), 1.0, 1.20),
}
def draft_cost(kind, dd):
    if dd == 0: return 0.0
    return 0.4 + 0.3 * dd if kind == "dspark" else 0.5 + 1.0   # DMTP: MTP 1회 + DFlash 1회(블록 길이 무관)

res = {}
for name, (sh, dn, sy, P, disc, up) in SC.items():
    cache = {}
    def step_ms(m):
        if m not in cache:
            cache[m] = {dm: dn * (1 + .03 * (m - 1)) + run_u(g, P, hit(share, dm), sh, UM[m]) + sy for dm in ("en", "ko", "code")}
        return cache[m]
    row = {}
    for dm in ("en", "ko", "code"):
        base = 1000 / step_ms(1)[dm]
        best = {}
        for kind in ("dspark", "dmtp"):
            # 샘플링·작은 표본 할인은 추가 토큰에 곱함. DMTP는 추가 토큰 배율 + 상한 4.3
            # (HyperDFlash, V4-Flash T=0 블록6 최고 벤치 tau 4.29)
            cand = []
            for dd in range(0, 7 if kind == "dmtp" else 5):
                tau = 1 + (tps_step(P0[dm], dd) - 1) * disc
                if kind == "dmtp": tau = min(4.3, 1 + (tau - 1) * up)
                t = step_ms(dd + 1)[dm] + draft_cost(kind, dd)
                cand.append((1000 * tau / t, dd))
            best[kind] = max(cand)
        row[dm] = (base, best["dspark"], best["dmtp"])
    res[name] = row
    print(name, " | ".join(f"{dm}: 없음 {b:4.1f}  DSpark {s[0]:5.1f}(초안{s[1]})  DMTP {m[0]:5.1f}(초안{m[1]})" for dm, (b, s, m) in row.items()))
