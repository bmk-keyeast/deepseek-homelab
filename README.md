# deepseek-homelab

중고 서버 2대와 GPU·가속기를 섞어 **DeepSeek-V4.1-Flash-1017**을 집에서 돌리는 하드웨어 구조와 최적화 방법.
추론 엔진 자체(C++ / CPU·tt-metal·CUDA 백엔드)는 [tuff](https://github.com/bmk-keyeast/tuff)에서 만든다. 이 저장소는
**무엇을 사서 어디에 꽂고, 엔진이 그 위에서 무엇을 해야 빠른가**만 다룬다.

| 문서 | 내용 |
|---|---|
| [docs/hardware.md](docs/hardware.md) | 장비, 슬롯 배치, 단계별 구매 순서, 예산 |
| [docs/optimization.md](docs/optimization.md) | 장치별 가중치 형식, 전문가 캐시 정책, 동기화, MTP, Engram, 1GB 페이지, 카드별 커널 요령 |
| [docs/measurements.md](docs/measurements.md) | GitHub Actions에서 실제 가중치로 잰 값과 속도 모델 |
| [docs/redteam.md](docs/redteam.md) | 예상 TPS보다 낮아질 수 있는 이유(레드팀), 변경안·T8/T8D·DGX Spark 비교. 그림: [docs/redteam.html](docs/redteam.html) |

![홈랩 최종 구성](docs/layout.svg)

## 모델

| 항목 | 값 |
|---|---|
| 층 | 40 (+ DSpark MTP 3층) |
| 전문가 | 층당 routed 384개 중 6개 + 공유 1개, 크기 3 × 5120 × 2304 (35.4M 파라미터) |
| 가중치 | 전문가 FP4 e2m1 + 32개마다 e8m0 스케일 (4.25비트, 개당 18.8MB, 전체 15,360개 약 289GB), 나머지 FP8 |
| dense | 토큰당 약 7.3G 파라미터를 읽음 (attention·공유 전문가·라우터·LM head) |
| Engram | 1·14층 n-gram 테이블 196GB (토큰당 몇 KB만 읽음) |
| 체크포인트 | 약 510GB |

## 결론 요약

- **최종 구성 (예산 60만 원):** HR630X(리더, CPU2만 사용) + X99-T8(팔로워), CX3 FDR 직결.
  VRAM = p150a 32 + V100 16 + MI50 16 × 3 + 4060 Ti 16 + 2070S 8 = **120GB**, 램 64 + 128 = **192GB**.
- **K200은 사지 않는다.** 같은 돈이면 MI50이 같거나 빠르고, 검증 위험·정수 전용 백엔드·INT4 손실·호출당 34.8µs 고정 비용이 없다.
- **양자화 먼저, 원본은 나중에.** 전문가별 혼합 비트(자주 쓰는 전문가는 높게, 드문 전문가는 낮게)로 시작하고,
  DDR4 2장(+32GB)을 더하면 원본 FP4가 전부 램+VRAM에 들어간다.
- **예상 속도 (±30%, MTP 없음 / MTP 포함):** MI50 2장 54~69 / 70~100 t/s, MI50 3장 65~78 / 87~130 t/s.
  MTP 없는 쪽이 실측 적중률을 그대로 쓴 믿을 만한 값이다. 층당 동기화(약 6ms/토큰)가 바닥이라 MTP 없이 80 t/s 근처에서 막힌다.
- **가장 큰 변수는 프로필이다.** 다른 도메인의 사용 빈도로 전문가를 배치하면 균등 배치보다도 나쁘다
  (VRAM 46%에서 39~59%). 같은 도메인 프로필이면 91~96%.

## 출처

- 실측: tuff의 [results/ds_trace.md](https://github.com/bmk-keyeast/tuff/blob/main/results/ds_trace.md)
  (공식 `inference/model.py`를 CPU로 스트리밍 실행), [results/ds_fp4.md](https://github.com/bmk-keyeast/tuff/blob/main/results/ds_fp4.md)
- 가격: 사용자가 보는 시엔위(闲鱼) 가격. 검색 가격이 아니다.
- 배치·커널 아이디어 일부는 Gemini의 정리를 검토해 반영했다. 실측과 어긋난 부분은 각 문서에 고쳐 적었다.
