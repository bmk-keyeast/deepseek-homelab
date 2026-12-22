import importlib.util, sys
spec = importlib.util.spec_from_file_location("mc", "mc.py"); 
src = open("mc.py").read().split("print(\"hit |")[0]; exec(src)
H53 = dict(en=.951, ko=.973, code=.928)   # doc: 53% VRAM, mixed profile + 5 copies
H35 = dict(en=.850, ko=.916, code=.788)   # FP4 original: ~34.5% of experts fit in VRAM
rows = []
for name, H, mode, dense, sync in [
    ("S0 문서 모델", H53, "doc", 3.5, 6.0),
    ("S1 FP4 원본 용량(VRAM 34.5%)", H35, "doc", 3.5, 6.0),
    ("S2 S1 + 층별 배리어(샤딩 없음)", H35, "mc", 3.5, 6.0),
    ("S3 S2 + dense 실효 + 동기화 75µs", H35, "mc", 3.9, 9.0),
    ("S4 최악: 동기화 100µs + 노드 순차 dense", H35, "mc", 5.4, 12.0),
    ("M  S1 + 전문가 샤딩(GPU·CPU) 완료", H35, "shard", 3.9, 6.0),
    ("M2 문서 적중률 + 층별 배리어(샤딩 없음)", H53, "mc", 3.5, 6.0),
]:
    out = []
    for d in ("en", "ko", "code"):
        doc, mc, p95 = run(H[d], 1200)
        _, sh, _ = run(H[d], 1200, True, True) if mode == "shard" else (0, 0, 0)
        e = {"doc": doc, "mc": mc, "shard": sh}[mode] * 1e3
        out.append((e, 1000 / (dense + e + sync)))
    print(name, " | ".join(f"exp {e:5.2f}ms → {t:4.1f} t/s" for e, t in out))
