# 구매 검증: 부품을 하나씩 빼거나 가정을 바꿔 mi50x2.py 속도 모델을 다시 돌린다 (2단계 구성, 중간 조건)
# 사용: python buy_check.py
import sys, os; sys.argv=["x","none"]; sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
import mi50x2 as M
d0=M.dev
def drop(*names, keep_mi=2):
    def f(*a):
        D,x,b=d0(*a); out=[]; k=0
        for d in D:
            if d[0] in names: continue
            if d[0]=="MI50":
                k+=1
                if k>keep_mi: continue
            out.append(d)
        return out,x,b
    return f
def case(name,f=None,**k):
    M.dev=f or d0; M.run(name,**k); M.dev=d0
case("기준")
case("MI50 0장",drop(keep_mi=0)); case("MI50 0장, 리더 램 152GB",drop(keep_mi=0),ram=(152,120)); case("MI50 0장, 콜드 2.5비트",drop(keep_mi=0),cold=2.5,warm=2.5)
case("MI50 1장",drop(keep_mi=1)); case("MI50 1장, 리더 램 152GB",drop(keep_mi=1),ram=(152,120))
case("V100 없음",drop("V100")); case("DDR4 4장 (64GB, 4채널)",bw=(45.,44.6,44.6),ram=(56,120)); case("2070S 안 씀",cap2070=0)
for m in (.35,.45,.70): case(f"MI50 커널 {m:.0%}",mi=m)
for s in (7.,11.,13.): case(f"동기화 {s:g}ms",sync=s)
