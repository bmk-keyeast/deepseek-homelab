# MI50 W4A16 언팩 비트 트릭 검증 (numpy, 하드웨어 불필요)
# 1) e2m1 니블 -> fp16 (값 x 2^-14), 2) e4m3 -> fp16 (값 x 2^-8),
# 3) 로드 시 재배치 레이아웃: dword 1개(가중치 8개) -> half2 4개를 VALU 11개로
import numpy as np
E2M1 = np.array([0, .5, 1, 1.5, 2, 3, 4, 6, -0., -.5, -1, -1.5, -2, -3, -4, -6], np.float32)

def nib2h(n):                      # 니블 하나 -> fp16 비트: 크기 3비트를 9~11, 부호를 15로
    return ((n & 7) << 9) | ((n >> 3) << 15)
h = np.array([nib2h(n) for n in range(16)], np.uint16).view(np.float16).astype(np.float32)
assert np.array_equal(h * 2.0**14, E2M1), (h * 2**14, E2M1)

def e4m3(b):                        # OCP e4m3fn 참조 디코드
    s, e, m = b >> 7, (b >> 3) & 15, b & 7
    v = (m / 8) * 2.0**-6 if e == 0 else (1 + m / 8) * 2.0**(e - 7)
    return -v if s else v
ok = 0
for b in range(256):
    if b & 0x7F == 0x7F: continue   # NaN 제외 (스케일에 안 나옴)
    f = np.array([((b & 0x7F) << 7) | ((b >> 7) << 15)], np.uint16).view(np.float16)[0]
    assert float(f) * 2.0**8 == e4m3(b), b; ok += 1

# 재배치: 16비트 반쪽마다 값 A,B,C,D. 출력 마스크 M = 크기 비트 9~11 + 부호 비트 15
# A: 크기 9~11, 부호 15   -> q & M                                   (1)
# B: 크기 6~8,  부호 12   -> (q << 3) & M                            (2)
# C: 크기 3~5,  부호 13   -> ((q << 6) & 0x0E000E00) | ((q << 2) & 0x80008000)  (4: lshl, and, lshl, and_or)
# D: 크기 0~2,  부호 14   -> ((q << 9) & 0x0E000E00) | ((q << 1) & 0x80008000)  (4)
POS = {"A": (9, 15), "B": (6, 12), "C": (3, 13), "D": (0, 14)}
used = sorted(b for m, s in POS.values() for b in (m, m + 1, m + 2, s))
assert used == list(range(16)), used           # 16비트를 정확히 한 번씩 씀
def pack(vals):                     # vals: 니블 8개 [A_lo,B_lo,C_lo,D_lo,A_hi,B_hi,C_hi,D_hi]
    q = 0
    for half in (0, 1):
        for k, key in enumerate("ABCD"):
            n = vals[half * 4 + k]; m, s = POS[key]
            q |= ((n & 7) << (m + 16 * half)) | ((n >> 3) << (s + 16 * half))
    return np.uint32(q)
M = np.uint32(0x8E008E00); MM = np.uint32(0x0E000E00); MS = np.uint32(0x80008000)
def unpack(q):
    q = np.uint32(q)
    return [q & M, (q << 3) & M, ((q << 6) & MM) | ((q << 2) & MS), ((q << 9) & MM) | ((q << 1) & MS)]
rng = np.random.default_rng(0)
for _ in range(20000):
    v = rng.integers(0, 16, 8)
    for k, r in enumerate(unpack(pack(v))):
        lo, hi = np.array([r & 0xFFFF, r >> 16], np.uint16).view(np.float16).astype(np.float32) * 2.0**14
        assert lo == E2M1[v[k]] and hi == E2M1[v[4 + k]]
print(f"e2m1->fp16 16/16 일치, e4m3->fp16 {ok}/254 일치, 재배치 언팩 20000 dword 일치 (VALU 11개/dword)")
