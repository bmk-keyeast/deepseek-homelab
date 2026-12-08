# docs/img/*.svg 생성기. python make_figs.py
import os
OUT = os.path.join(os.path.dirname(__file__), "..", "..", "docs", "img")
FONT = "'Noto Sans KR','Malgun Gothic','Apple SD Gothic Neo',sans-serif"
INK, INK2, LINE = "#191919", "#666666", "#c8c8c8"
C = {"gpu": ("#257de0", "#eaf2fc"), "mem": ("#00b894", "#e3f6f1"), "sto": ("#f2a600", "#fdf3dc"),
     "net": ("#6a4ce2", "#eeebfc"), "plan": ("#8a8a8a", "#ffffff"), "cpu": ("#c8c8c8", "#fafafa")}

def esc(s): return s.replace("&", "&amp;").replace("<", "&lt;")
def text(x, y, s, size=12, w=400, fill=INK, anchor="start", extra=""):
    return f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{w}" fill="{fill}" text-anchor="{anchor}" {extra}>{esc(s)}</text>'
def rect(x, y, w, h, kind, r=6, dash=False, sw=1.5):
    st, fi = C[kind]
    d = ' stroke-dasharray="5 4"' if dash else ""
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fi}" stroke="{st}" stroke-width="{sw}"{d}/>'
def card(x, y, w, h, kind, title, lines=(), dash=False, tag=None):
    o = [rect(x, y, w, h, kind, dash=dash), text(x + 10, y + 18, title, 12.5, 600)]
    if tag: o.append(text(x + w - 8, y + 18, tag, 11, 400, INK2, "end"))
    for i, s in enumerate(lines): o.append(text(x + 10, y + 34 + i * 15, s, 11, 400, INK2))
    return "".join(o)
def svg(w, h, body, title):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" font-family="{FONT}" role="img" aria-label="{esc(title)}">'
            f'<title>{esc(title)}</title><rect width="{w}" height="{h}" fill="#ffffff"/>{body}</svg>')

# ---------- 1. 시스템 구성 ----------
def system():
    b = [text(20, 34, "홈랩 최신 구성 (2026-12-08)", 20, 700),
         text(1080, 34, "실선 = 보유·확정 · 점선 = 계획·미래", 12, 400, INK2, "end")]
    # 리더
    b += [rect(20, 56, 520, 494, "cpu", r=10), text(36, 82, "리더 · Lenovo HR630X", 16, 700),
          text(36, 100, "Xeon Platinum 8259CL × 2 (Cascade Lake, AVX-512) · 소켓 간 UPI", 11.5, 400, INK2)]
    b += [rect(34, 114, 182, 422, "cpu", r=8), text(46, 136, "CPU1 · 보조 소켓", 13, 700)]
    b += [card(44, 146, 162, 52, "mem", "램 8GB", ["지금은 부팅용만"]),
          card(44, 206, 162, 66, "mem", "DDR4 6채널 채우기", ["네 번째 콜드 풀", "예상 +9~12%"], dash=True, tag="계획"),
          card(44, 280, 162, 66, "sto", "NVMe 256GB+", ["x8 · DRAM 있는 TLC", "Engram 196GB 전용"]),
          card(44, 354, 162, 82, "sto", "옵테인 DCPMM", ["App Direct 128GB × 2", "Engram을 메모리로", "지연 약 0.3µs"], dash=True, tag="미래"),
          card(44, 444, 162, 52, "sto", "SATA SSD", ["OS"])]
    b += [rect(226, 114, 300, 422, "cpu", r=8), text(238, 136, "CPU2 · 작업 소켓", 13, 700)]
    b += [card(236, 146, 280, 52, "mem", "DDR4-2133 6채널 96GB", ["16GB×4 보유 + ×2 추가 · 콜드 행 약 43%"])]
    devs = [("p150a 32GB", "x16", "프리필 · 라우터 SRAM · 핫 캐시"), ("V100 16GB (SXM2)", "x8", "dense · 핫 캐시 · CUDA 12.9"),
            ("MI50 #1 16GB", "x8", "dense · 핫 캐시"), ("MI50 #2 16GB", "x8", "dense · 핫 캐시")]
    y = 206
    for n, l, s in devs:
        b.append(card(236, y, 280, 46, "gpu", n, [s], tag=l)); y += 52
    b.append(card(236, y, 280, 46, "net", "CX3 FDR (544+FLR)", ["노드 간 RDMA"], tag="x8")); cx3_l = y + 23; y += 56
    b += [text(238, y + 8, "허브: 도어벨 폴링 · 부분합 · 시장 결정", 11.5, 600),
          text(238, y + 25, "CPU 레인: 콜드 청크 작업자 8~10코어", 11.5, 400, INK2)]
    # 팔로워
    b += [rect(580, 56, 500, 494, "cpu", r=10), text(596, 82, "팔로워 · Huananzhi X99-T8D", 16, 700),
          text(596, 100, "E5-2686 v4 × 2 (Broadwell, 소켓당 18코어, AVX2) · 소켓 간 QPI", 11.5, 400, INK2)]
    b += [rect(594, 114, 236, 422, "cpu", r=8), text(606, 136, "소켓1", 13, 700)]
    b += [card(604, 146, 216, 52, "mem", "DDR3-2133 4채널 64GB", ["오버클럭 확인 · 콜드 행 약 28%"])]
    y = 206
    for n, l, s in [("RTX 4060 Ti 16GB", "x8", "핫 캐시 · 프리필 보조"), ("MI50 #4 16GB", "x8", "핫 캐시")]:
        b.append(card(604, y, 216, 46, "gpu", n, [s], tag=l)); y += 52
    b.append(card(604, y, 216, 46, "net", "CX3 FDR", ["소켓1 x16#3 · lspci로 확인"], tag="x8")); cx3_f = y + 23; y += 56
    b += [card(604, 380, 216, 52, "sto", "SATA SSD", ["OS · 시작 로드만"]),
          text(606, 456, "허브: 부분합을 합쳐 1메시지", 11.5, 600), text(606, 473, "CPU 레인 작업자", 11.5, 400, INK2)]
    b += [rect(840, 114, 226, 422, "cpu", r=8), text(852, 136, "소켓2", 13, 700)]
    b += [card(850, 146, 206, 52, "mem", "DDR3-2133 4채널 64GB", ["콜드 행 약 28%"]),
          card(850, 206, 206, 46, "gpu", "MI50 #3 16GB", ["핫 캐시"], tag="x16"),
          card(850, 258, 206, 46, "plan", "빈 x16", ["여유 슬롯"], dash=True),
          text(852, 330, "CPU 레인 작업자", 11.5, 400, INK2)]
    # 링크
    st = C["net"][0]
    b += [f'<path d="M516 {cx3_l} H560 V{cx3_f} H604" fill="none" stroke="{st}" stroke-width="3"/>',
          text(560, (cx3_l + cx3_f) / 2, "FDR 56Gb/s", 11, 600, st, "middle", f'transform="rotate(-90 560 {(cx3_l + cx3_f) / 2})" dy="-6"')]
    # 요약
    chips = [("VRAM 128GB", "GPU 7장 · 핫 전문가 105.6GB"), ("램 224GB", "DDR4 96 + DDR3 128 · 콜드 183GB"),
             ("Engram 196GB", "리더 NVMe → 미래 DCPMM"), ("노드 간 트래픽", "층당 부분합 1회 · 수십 KB")]
    x = 20
    for t, s in chips:
        b += [f'<rect x="{x}" y="566" width="257" height="52" rx="8" fill="#f4f4f4"/>', text(x + 12, 588, t, 14, 700), text(x + 12, 606, s, 11.5, 400, INK2)]
        x += 267
    lg = [("gpu", "GPU"), ("mem", "램"), ("sto", "저장장치"), ("net", "네트워크")]
    x = 20
    for k, n in lg:
        b += [rect(x, 634, 14, 14, k, r=3), text(x + 20, 646, n, 11.5, 400, INK2)]; x += 90
    return svg(1100, 660, "".join(b), "홈랩 최신 구성도")

# ---------- 2. 용량 배치 ----------
def placement():
    W, X0, BW = 900, 180, 680
    rows = [("VRAM", 128, [("핫 전문가 105.6", 105.6, "#257de0", "#ffffff"), ("주황: dense·MTP·초안 15.4", 15.4, "#f47230", INK), ("회색: KV·작업 7", 7, "#d9d9d9", INK)]),
            ("램 (두 노드)", 224, [("콜드 전문가 183 (리더 79 · 팔로워 104)", 183, "#00b894", INK), ("회색: OS 16", 16, "#d9d9d9", INK), ("여유 25", 25, "#eeeeee", INK)]),
            ("NVMe (리더)", 256, [("Engram 196", 196, "#f2a600", INK), ("prefix 캐시 40", 40, "#d9d9d9", INK), ("", 20, "#eeeeee", INK)]),
            ("DCPMM (미래)", 256, [("Engram 196", 196, "#f2a600", INK), ("", 60, "#eeeeee", INK)])]
    scale = BW / 256
    b = [text(20, 32, "어디에 무엇을 두나 (GB)", 18, 700), text(20, 52, "막대 길이는 같은 눈금(256GB = 전체 폭)", 11.5, 400, INK2)]
    y = 76
    for name, cap, segs in rows:
        b.append(text(X0 - 12, y + 22, name, 13, 600, INK, "end"))
        b.append(text(X0 - 12, y + 38, f"{cap}GB", 11, 400, INK2, "end"))
        x = X0; small = []
        for lab, v, col, tc in segs:
            w = v * scale
            dash = ' stroke="#8a8a8a" stroke-dasharray="4 3"' if name.startswith("DCPMM") else ""
            b.append(f'<rect x="{x:.1f}" y="{y}" width="{max(w - 2, 1):.1f}" height="40" rx="4" fill="{col}"{dash}/>')
            if lab and w > 60: b.append(text(x + 8, y + 25, lab, 11.5, 600 if tc == "#ffffff" else 400, tc))
            elif lab: small.append(lab)
            x += w
        if small: b.append(text(x + 12, y + 25, " · ".join(small), 11.5, 400, INK2))
        y += 62
    b += [text(20, y + 8, "· 전문가는 VRAM과 램 사이에서만 움직인다. SSD는 시작 로드와 Engram에만 쓴다.", 12, 400, INK2),
          text(20, y + 28, "· 콜드 전문가는 소켓 세 개(리더 CPU2 43% · 팔로워 소켓1·2 각 28%)에 행 단위로 나눈다.", 12, 400, INK2)]
    return svg(W, y + 44, "".join(b), "용량 배치")

# ---------- 3. 예상 TPS ----------
TPS = {"최악": {"영어": (32.2, 38.6), "한국어": (36.3, 48.0), "코드": (29.2, 63.7)},
       "중간": {"영어": (53.6, 67.7), "한국어": (60.0, 87.8), "코드": (48.6, 112.1)},
       "최상": {"영어": (68.6, 91.0), "한국어": (77.8, 120.2), "코드": (61.9, 148.9)},
       "최상+CPU1": {"영어": (74.6, 102.2), "한국어": (81.8, 133.7), "코드": (68.4, 178.2)}}
def tps():
    W, H = 960, 420
    PW, PH, top, left, gap = 290, 280, 80, 50, 20
    b = [text(20, 30, "예상 decode 속도 (t/s, 모델값)", 18, 700),
         text(20, 50, "같은 눈금 · 막대 위 숫자는 최상 시나리오만 · 전체 값은 표 참고", 11.5, 400, INK2)]
    # 범례
    for i, (col, n) in enumerate((("#257de0", "MTP 없음"), ("#f47230", "DMTP (엄격 무손실)"))):
        b += [f'<rect x="{600 + i * 120}" y="20" width="12" height="12" rx="2" fill="{col}"/>', text(618 + i * 120, 31, n, 12, 400, INK)]
    ymax = 200
    for p, dom in enumerate(("영어", "한국어", "코드")):
        x0 = left + p * (PW + gap)
        b.append(text(x0, top - 10, dom, 14, 700))
        for t in (0, 50, 100, 150, 200):
            yy = top + PH - t / ymax * PH
            b.append(f'<line x1="{x0}" x2="{x0 + PW}" y1="{yy:.1f}" y2="{yy:.1f}" stroke="#ececec"/>')
            if p == 0: b.append(text(x0 - 6, yy + 4, str(t), 10.5, 400, INK2, "end"))
        gw = PW / 4
        for g, sc in enumerate(TPS):
            a, d = TPS[sc][dom]
            for k, (v, col) in enumerate(((a, "#257de0"), (d, "#f47230"))):
                bx = x0 + g * gw + 10 + k * 26; h = v / ymax * PH; by = top + PH - h
                b.append(f'<path d="M{bx} {top + PH} V{by + 4:.1f} Q{bx} {by:.1f} {bx + 4} {by:.1f} H{bx + 20} Q{bx + 24} {by:.1f} {bx + 24} {by + 4:.1f} V{top + PH} Z" fill="{col}"/>')
                if sc == "최상": b.append(text(bx + 12, by - 5, f"{v:.0f}", 11, 600, INK, "middle"))
            b.append(text(x0 + g * gw + 35, top + PH + 18, sc.replace("최상+CPU1", "+CPU1"), 11, 400, INK2, "middle"))
        b.append(f'<line x1="{x0}" x2="{x0 + PW}" y1="{top + PH}" y2="{top + PH}" stroke="#999"/>')
    b.append(text(20, H - 14, "최악: 샤딩 없음·동기화 12ms · 중간: 행 샤딩·9ms · 최상: 행 샤딩·5.5ms·DDR4 96GB · +CPU1: 최상 + 리더 CPU1 DDR4 콜드 풀", 11, 400, INK2))
    return svg(W, H, "".join(b), "예상 decode 속도")

for name, f in (("system.svg", system), ("placement.svg", placement), ("tps.svg", tps)):
    open(os.path.join(OUT, name), "w", encoding="utf-8").write(f())
    print("wrote", name)
