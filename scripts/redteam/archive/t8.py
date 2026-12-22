exec(open("swap.py").read().split("for shard in")[0])
T8D=[(45,56),(39,60),(39,60)]
T8_1600=[(45,56),(33,120)]      # 1소켓 2DPC 1600 실효
T8_1866=[(45,56),(39,120)]      # 1소켓이 1866으로 돈다면
for shard in (False,True):
    print("== 샤딩", "있음" if shard else "없음", "(동기화 9ms)")
    for n,P in (("T8 (2DPC 1600)",T8_1600),("T8 (1866 가정)",T8_1866),("T8D (1DPC 1866)",T8D)):
        cfg(n, gpus(), P, 100, shard)
