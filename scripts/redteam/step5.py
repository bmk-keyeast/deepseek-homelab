# Step 5 (Preview 구조 기준) 홈랩 추정: MoE 88층 × 352개 중 8개, 전문가 3×4096×1536 = 18.87M, NVFP4(4.5비트) 10.6MB
exec(open("ideas.py").read().split("BASE = {")[0])
L, K, EB = 88, 8, 10.6e6
FIX = 2.0e-3 / 40
NEXP = 88 * 352
share = 105e9 / EB / NEXP
dense5 = 13.3 / 1.97          # FP8 비전문가 13.3GB / 리더 GPU 실효 1,970GB/s
UM5 = {m: 8 * r for m, r in {1: 1, 2: 1.62, 3: 2.13, 4: 2.6}.items()}
P4 = pools(ddr4=True) + [(67.5, 0)]
P3 = pools() + [(45, 0)]       # CPU1 4채널만 (용량상 필수)
def go(name, sync40, P, cold, avoid, mtp_disc, N=150):
    sync = sync40 / 40 * 92
    out = []
    for dm in ("en", "ko", "code"):
        h0 = hit(share, dm); h = h0 + (1 - h0) * avoid
        st = lambda m: dense5 * (1 + .03 * (m - 1)) + run_v(g, P, h, True, UM5[m], cold, N) + sync
        base = 1000 / st(1); best = (base, 0)
        for dd in range(1, 4):
            tau = 1 + (tps_step(P0[dm], dd) - 1) * mtp_disc
            best = max(best, (1000 * tau / (st(dd + 1) + 0.6 * dd), dd))
        out.append((base, best))
    print(f"{name:36s} 없음 " + " / ".join(f"{b:5.1f}" for b, _ in out) + " | MTP3 " + " / ".join(f"{x[0]:5.1f}({x[1]})" for _, x in out), flush=True)
print(f"VRAM 전문가 {share*100:.1f}%  dense {dense5:.2f}ms")
go("최악급 (CPU1 4ch, 동기화 9ms/40층)", 9.0, P3, 1.0, 0.0, .8)
go("최상 (DDR4+CPU1 6ch, 5.5ms/40층)", 5.5, P4, 1.0, 0.0, 1.0)
go("극한 (+콜드 2.25비트, 미스-65%, 2.5ms/40층)", 2.5, P4, 2.25 / 4.5, .65, 1.0)
