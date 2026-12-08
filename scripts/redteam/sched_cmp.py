# 전문가 오프로딩 방식 비교 (Strata 규칙 / VoltaXceed WaterFill / 교체 시점 / CPU 꼬리 지연), 최상 시나리오 MTP 없음·DMTP 검증 창
# 미스 전문가는 홈 소켓 풀에서 계산. GPU로 당겨도 같은 소켓 DRAM을 읽으므로 DRAM 바이트는 줄지 않는다.
exec(open("mtp.py").read().split("res = {}")[0])
P = pools(ddr4=True) + [(67.5, 0)]            # 최상: CPU2 DDR4 + 팔로워 2소켓 + CPU1 6채널
SYNC, DN = 5.5, d1
LINK = 25e9                                    # 노드당 GPU PCIe 합 (x16 Gen3 1장 + x8 여러 장, 실효)
CHUNK_T = 0.52e6 / 5e9                         # 64뉴런 청크 하나를 작업자 1명이 읽는 시간 (코어당 약 5GB/s)
pb = np.array([x[0] for x in P]) * 1e9; pw = np.array([max(x[1], 1) for x in P], float); pw /= pw.sum()
gb = sum(x[1] for x in g) * 1e9

def strata_link(m, R):                         # Strata pcie_share_rule: link/(link+1.85R), 0.05 단위, [0.10, 0.95]
    s = min(.95, max(.10, round(LINK / (LINK + 1.85 * R) / .05) * .05))
    return int(m * s)

def layer(nh, homes, policy, stall_p, stall_s, copy_bytes):
    tg = nh * EB / gb
    worst = 0.0
    for i in range(len(P)):
        m = int((homes == i).sum())
        if m == 0: continue
        j = {"allcpu": 0, "strata": strata_link(m, pb[i]), "waterfill": 0}[policy]
        dram = (m * EB + copy_bytes[i]) / pb[i]     # CPU 계산 + GPU 당기기 + 교체 복사 모두 같은 DRAM
        t = dram + (j * EB / LINK if j else 0)
        if rng.random() < stall_p:                  # 작업자 한 명 정지
            t += stall_s if policy == "strata" else max(0.0, stall_s + CHUNK_T - dram)
        worst = max(worst, t)
    return max(tg, worst + (FIX if worst else 0))

def tps(dm, U, policy, swaps_per_tok=0.0, idle_gated=True, stall_p=0.0, stall_s=0.0, N=300):
    h = hit(share, dm); tot = []
    for _ in range(N):
        cb = np.zeros(len(P))
        if swaps_per_tok and not idle_gated:        # 교체 복사를 층들에 고르게 흩뿌림 (CPU 계산과 겹침)
            cb = np.full(len(P), swaps_per_tok * EB / L / len(P))
        t = 0.0
        lo, fr = int(U), U - int(U)
        for _l in range(L):
            k = lo + (rng.random() < fr)
            hm = rng.random(k) < h
            homes = rng.choice(len(P), k - hm.sum(), p=pw)
            t += layer(hm.sum(), homes, policy, stall_p, stall_s, cb)
        tot.append(t)
    step = DN + np.mean(tot) * 1e3 + SYNC
    return 1000 / step

for U, name in ((UM[1], "MTP 없음"), (UM[4], "검증 4토큰(U=15.6, 스텝당 t/s)")):
    print(f"== {name}")
    for lab, kw in [("전부 CPU (=우리 WaterFill 결과)", dict(policy="allcpu")),
                    ("Strata 규칙 (pcie-frac 최소 0.10)", dict(policy="strata")),
                    ("교체 5개/토큰, CPU 계산과 겹침", dict(policy="waterfill", swaps_per_tok=5, idle_gated=False)),
                    ("교체 12개/토큰, 겹침", dict(policy="waterfill", swaps_per_tok=12, idle_gated=False)),
                    ("교체 5개/토큰, 놀 때만 (VX 방식)", dict(policy="waterfill", swaps_per_tok=5, idle_gated=True)),
                    ("작업자 정지 2%·200µs, 고정 분배", dict(policy="strata", stall_p=.02, stall_s=200e-6)),
                    ("작업자 정지 2%·200µs, 청크 클레임", dict(policy="waterfill", stall_p=.02, stall_s=200e-6)),
                    ("작업자 정지 5%·300µs, 고정 분배", dict(policy="strata", stall_p=.05, stall_s=300e-6)),
                    ("작업자 정지 5%·300µs, 청크 클레임", dict(policy="waterfill", stall_p=.05, stall_s=300e-6))]:
        print(f"  {lab:34s} " + " / ".join(f"{tps(dm, U, **kw):5.1f}" for dm in ("en", "ko", "code")), flush=True)
