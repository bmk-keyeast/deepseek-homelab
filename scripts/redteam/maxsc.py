# 극한 시나리오: 최상 + CPU1 램 풀 + 콜드 2.25비트 + 적응 보정(미스 -30%) + 캐시 인지 라우팅(-50%) + 동기화 2~3ms + dense 개선
exec(open("ideas.py").read().split("BASE = {")[0])
P4 = pools(ddr4=True) + [(67.5, 0)]
def go(name, sync, dn, avoid, cold, up=1.2, N=200):
    out = []
    for dm in ("en", "ko", "code"):
        h0 = hit(share, dm); h = h0 + (1 - h0) * avoid
        st = lambda m: dn * (1 + .03 * (m - 1)) + run_v(g, P4, h, True, UM[m], cold, N) + sync
        base = 1000 / st(1); best = (base, 0)
        for dd in range(1, 7):
            tau = min(4.3, 1 + (tps_step(P0[dm], dd) - 1) * up)
            best = max(best, (1000 * tau / (st(dd + 1) + draft_cost("dmtp", dd)), dd))
        out.append((base, best))
    print(f"{name:34s} 없음 " + " / ".join(f"{b:5.1f}" for b, _ in out) + " | DMTP " + " / ".join(f"{x[0]:5.1f}({x[1]})" for _, x in out), flush=True)
c = 2.25 / 4.25
go("현실적 극한 (sync 3, 미스-65%)", 3.0, d1, .65, c)
go("공격적 극한 (sync 2, 미스-65%)", 2.0, d1, .65, c)
go("+ dense 3.0ms", 2.0, 3.0, .65, c)
go("이론 천장 (미스 0, sync 2, dense 3.0)", 2.0, 3.0, 1.0, c)
print("dense d1 =", round(d1, 2))
