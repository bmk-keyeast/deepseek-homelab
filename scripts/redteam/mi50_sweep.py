# MI50 실효 대역폭·층당 GPU 고정 비용 스윕 (최상 시나리오). 사용: python mi50_sweep.py 0.55 0  (효율, µs)
import sys
EFF = float(sys.argv[1]); GFIX = float(sys.argv[2]) * 1e-6
D3 = 39 * 2133 / 1866
sw = open("swap.py").read().split("for shard in")[0].replace("MI = 1024 * .55", f"MI = 1024 * {EFF}")
exec(sw)
def pools(ddr4=False, ddr3=D3):
    return [(45*1.5 if ddr4 else 45, 88 if ddr4 else 56), (ddr3, 60), (ddr3, 60)]
exec(open("p150.py").read().split("for pe in")[0].split("\n", 1)[1])
src = open("mtp.py").read().split("\n", 3)[3]
src = src.replace("fol = 1024 * .55 * 2", f"fol = 1024 * {EFF} * 2")
src = src.replace("if shard: tg = nh * EB / gb.sum()", "if shard: tg = nh * EB / gb.sum() + (GFIX if nh else 0)")
head, tail = src.split("res = {}")
exec(head)
SC = {"최상": (True, d1, 5.5, pools(ddr4=True), 1.0, 1.20)}
exec("res = {}" + tail)
