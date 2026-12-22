# 이전 계산 스크립트

MI50 4장·전부 FP4 구성과 동기화 9ms 단순 모델 때의 스크립트다. 지금 문서는 이 파일들을 쓰지 않는다. [docs/archive/redteam.html](../../../docs/archive/redteam.html)이 이 결과를 인용한다.

서로 `exec(open("swap.py"))`처럼 현재 폴더 기준으로 읽으므로 이 폴더에서 실행한다(`final_tps.py`는 위 폴더의 `mtp.py`도 읽는다). Windows에서는 `PYTHONUTF8=1`이 필요하다. `scen.py`는 1분 넘게 걸린다.

지금 쓰는 계산: [`mc1214.py`](../mc1214.py)(몬테카를로), [`lat_budget.py`](../lat_budget.py)(지연 예산), [`mi50x2.py`](../mi50x2.py)(구성 비교).
