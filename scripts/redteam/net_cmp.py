# 새 팔로워(E5-2686 v4 ×2, DDR3-2133 8채널) · CX3 노드 간 왕복 · SATA Engram 영향
# 콜드는 행 분할(대역폭 비율). 동기화 = 기준 5.5ms(층당 노드 간 왕복 15µs 가정 포함) + 40층 × (왕복 − 15µs)
exec(open("mtp.py").read().split("res = {}")[0])
gb = sum(x[1] for x in g) * 1e9
D3 = {"DDR3-1866": 39.0, "DDR3-2133": 39.0 * 2133 / 1866}

def step_ms(P, U, sync, extra=0.0, N=300):
    pb = sum(x[0] for x in P) * 1e9; tot = []
    for _ in range(N):
        t = 0.0
        for _l in range(L):
            k = int(U) + (rng.random() < U - int(U))
            hm = rng.random(k) < h; nh, nc = hm.sum(), k - hm.sum()
            t += max(nh * EB / gb, nc * EB / pb + FIX if nc else 0)
        tot.append(t)
    return d1 + np.mean(tot) * 1e3 + sync + extra

def engram_stall(R, drives, cache_hit, budget=0.40, iops=90e3, base=0.09):
    n = 24 * R * (1 - cache_hit)                      # 1층 Engram 읽기(행당 1 IO). 14층은 13층 뒤라 숨음
    return max(0.0, base + n / (drives * iops) * 1e3 - budget) if n else 0.0

pools3 = lambda d: [(67.5, 88), (d, 60), (d, 60)]
print("== 램 풀 (MTP 없음, 영/한/코드 t/s)")
for lab, P in [("리더 CPU2 + 팔로워 DDR3-1866", pools3(D3["DDR3-1866"])),
               ("리더 CPU2 + 팔로워 DDR3-2133", pools3(D3["DDR3-2133"])),
               ("  + 리더 CPU1 DDR4 6채널", pools3(D3["DDR3-2133"]) + [(67.5, 0)])]:
    r = []
    for dm in ("en", "ko", "code"):
        h = hit(share, dm); r.append(1000 / step_ms(P, UM[1], 5.5))
    tot = sum(x[0] for x in P); fol = 2 * P[1][0] / tot
    print(f"  {lab:30s} " + " / ".join(f"{x:5.1f}" for x in r) + f"   팔로워 행 몫 {fol*100:3.0f}% = {188*fol:4.0f}GB")

P = pools3(D3["DDR3-2133"])
print("== 노드 간 왕복 (층당 1회, MTP 없음 영어)")
h = hit(share, "en")
for rt in (5, 15, 30, 50, 75, 100):
    print(f"  왕복 {rt:3d}µs  {1000 / step_ms(P, UM[1], 5.5 + 40 * (rt - 15) / 1000):5.1f} t/s")
print("  소켓 건너기 +2µs/층  " + f"{1000 / step_ms(P, UM[1], 5.5 + 40 * 2 / 1000):5.1f} t/s")

print("== SATA Engram (1층 읽기 지연이 0층 뒤로 안 숨는 만큼 정지, 예산 0.4ms)")
for R, lab, U in ((1, "MTP 없음", UM[1]), (5, "DMTP 검증 5행", UM[4])):
    for drives, ch in ((1, 0), (2, 0), (4, 0), (1, .5), (2, .5)):
        st = engram_stall(R, drives, ch)
        base = step_ms(P, U, 5.5); s2 = base + st
        print(f"  {lab:12s} SATA {drives}장, 램 캐시 적중 {ch*100:3.0f}%: 스텝당 정지 {st:4.2f}ms → {(base/s2-1)*100:+5.1f}%")
    st = max(0.0, 0.06 + 24 * R / 400e3 * 1e3 - 0.40)
    print(f"  {lab:12s} (참고) NVMe 1장: 정지 {st:4.2f}ms")
