# 이전 구성(MI50 4장, 전부 FP4) 예상 TPS, V4.1-Flash-1214 텐서 크기. 지금 기준은 mi50x2.py: 팔로워 E5-2686 v4 ×2 + DDR3-2133(소켓 실효 약 44.6GB/s)
# mtp.py와 같은 모델. 바뀐 것은 팔로워 램 풀 속도뿐이고, "최상+CPU1"은 리더 CPU1에 DDR4 6채널 콜드 풀을 더한 경우.
D3 = 39 * 2133 / 1866
exec(open("swap.py").read().split("for shard in")[0])
def pools(ddr4=False, ddr3=D3):
    return [(45*1.5 if ddr4 else 45, 88 if ddr4 else 56), (ddr3, 60), (ddr3, 60)]
exec(open("p150.py").read().split("for pe in")[0].split("\n", 1)[1])
src = open("../mtp.py").read().split("\n", 3)[3]
head, tail = src.split("res = {}")
# 1214 실제 텐서 크기: 핫 전문가 101.4GB(DSpark 7.93GB·비전 포함), dense 8.21GB(LM head BF16)
assert "108e9" in head and "d1 = dense(PE)" in head
head = head.replace("108e9", "101.4e9").replace("d1 = dense(PE)", "d1 = dense(PE) * 8.21 / 7.3").replace("2 * 7.3 /", "2 * 8.21 /")
exec(head)
SC["최상+CPU1"] = (True, d1, 5.5, pools(ddr4=True) + [(67.5, 0)], 1.0, 1.20)
exec("res = {}" + tail)
