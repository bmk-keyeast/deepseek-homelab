exec(open("swap.py").read().split("for shard in")[0])
def G(pe):  # 2070S -> MI50 baseline; p150a efficiency pe
    return [("p150a",512*pe,24),("V100",900*.6,13),("MI50#1",MI,13),("MI50#2",MI,13),("MI50#3",MI,14),("MI50#4",MI,14),("4060Ti",288*.6,14)]
def dense(pe): return 7.3/((512*pe+540+MI*2)/1000)
for pe in (.43,.58,.75):
    d=dense(pe)
    for shard in (False,True):
        cfg(f"p150a {pe:.0%} ({512*pe:.0f}GB/s) dense {d:.2f}ms {'샤딩' if shard else '샤딩X'}", G(pe), pools(), 108, shard, dense=d)
print("== sync 6ms, 샤딩")
for pe in (.43,.75):
    cfg(f"p150a {pe:.0%}", G(pe), pools(), 108, True, dense=dense(pe), sync=6.0)
