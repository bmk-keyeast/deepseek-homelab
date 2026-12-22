# deepseek-homelab

중고 서버 2대에 GPU 6장을 섞어 **DeepSeek-V4.1-Flash-1214**를 집에서 돌린다.
이 저장소는 **무엇을 어디에 꽂고, 엔진이 그 위에서 무엇을 해야 빠른가**를 다룬다. 추론 엔진 자체는 [tuff](https://github.com/bmk-keyeast/tuff)에서 만든다.

> **상태 (2026-12-22):** 구성은 확정했고 엔진은 개발 중이다. 아래 속도는 모두 **모델값**이다. 하드웨어 실측은 아직 없다.

![홈랩 최신 구성](docs/img/system.svg)

## 한눈에

| | 값 |
|---|---|
| 노드 | 리더 HR630X (8259CL × 2) + 팔로워 X99-T8D (E5-2686 v4 × 2), CX3 FDR 직결 |
| GPU 6장 · VRAM 104GB | p150a 32 · V100 16 · MI50 16 × 2 · 4060 Ti 16 · 2070S 8 |
| 램 224GB | 리더 CPU2 DDR4-2133 6채널 96GB · 팔로워 DDR3-2133 8채널 128GB |
| 저장 | 리더 CPU1 옵테인 SSD P4800X 375GB (Engram + prefix 캐시) |
| 전문가 정밀도 | 1단계: VRAM은 전부 FP4, 램은 3.25비트 → 2단계: VRAM도 상위 10%만 FP4 (GPU 커널과 품질 관문 통과 후) |
| 엔진 방식 | 전문가 행 분할 · VoltaXceed식 VRAM 캐시 · 호스트 허브 도어벨 동기화 · DSpark 엄격 무손실 (DMTP는 직접 학습 후) |

![용량 배치](docs/img/placement.svg)

## 예상 속도

![예상 decode 속도](docs/img/tps.svg)

실제 1214 라우팅 기록 12개 글 위의 몬테카를로다([`mc1214.py`](scripts/redteam/mc1214.py)). 장치 대역폭, 단계 고정비, 왕복, 램, 수락률을 범위 안에서 뽑았다. 12개 글 평균 t/s.

| 엔진 단계 | DSpark 없음 (P10 / P50 / P90) | DSpark |
|---|---|---|
| E1: 커널을 층마다 띄우는 첫 엔진 | 38 / **42** / 48 | 55 / **62** / 69 |
| E2: 영속 커널 (목표) | 61 / **66** / 70 | 75 / **83** / 89 |
| E2 + dense 융합 + CPU 레인 고정비 등 지연 줄이기 전부 | **79** | **95** |
| 위 + p150a 상주 커널(dense 4장) + 초안을 검증과 겹침 | **88** | **110** (상한) |
| 참고: DGX Spark 2대 실측 (1017) | | 산문 81, 코드 118 |

- **하드웨어보다 엔진 단계가 큰 변수다.** 토큰 시간에서 노드 사이 왕복은 6~8%뿐이고, 장치가 연산 단계마다 치르는 고정비가 가장 크다(E1에서 dense 단계 고정비 39%). 순서는 MI50 영속 커널 → dense 융합 → CPU 레인 고정비 → p150a 상주 커널이다.
- **글마다 다르다.** E2 DSpark P50으로 대화 62, 영어 73, 한국어 80, 코드 94 t/s다. 대화가 가장 느리다.
- 근거, 지연 예산, p150a 재평가, FITQ 비교는 [04 성능](docs/04-performance.md)에 있다.

## 핵심 결정

1. **전문가는 VRAM과 램 사이에서만 움직인다.** SSD는 시작할 때 로드와 Engram 읽기에만 쓴다.
2. **콜드 전문가는 소켓 세 개에 행 단위로 나눈다**(72블록을 31 / 20 / 21로). 통째로 두면 약 30% 느려진다. 소켓 속도 차이는 비율 문제가 된다.
3. **VRAM 캐시는 VoltaXceed 방식이다.** 바이트당 가치 시장, 교체는 CPU 풀이 놀 때만 한다. CPU 레인은 청크 단위로 일을 가져가고, 마감을 넘긴 청크는 GPU가 넘겨받는다. 두 노드가 하나의 결정을 따른다.
4. **동기화는 호스트 허브 도어벨로 한다.** 노드 사이에는 층당 부분합이 한 번만 오간다. 노드 안 왕복 약 5~8µs, 노드 간 한 구간 약 4.5~7µs로 합쳐 토큰 시간의 6~8%다.
5. **dense는 첫 엔진에서 V100 + MI50 2장에 둔다.** p150a 상주 커널의 단계 고정비가 10µs 아래로 실측되면 4장 모두에 나눈다(+8%).
6. **추측 디코딩은 체크포인트에 든 DSpark, 엄격 무손실이 기본이다.** 실측 수락률이 낮으면 끈 프로필을 쓴다. DMTP는 드래프터를 직접 학습한 뒤의 선택지다.
7. **Engram 203GB는 리더 HR630X의 옵테인 SSD P4800X에 둔다.** DCPMM은 쓰지 않는다.
8. **하지 않는 것:** V100 HBM 클럭 언락, 느슨한 수락이나 캐시 인지 라우팅을 기본값으로 쓰기, SSD로 전문가 밀어내기, CUDA 13.

## 문서

| 문서 | 내용 |
|---|---|
| [01 하드웨어](docs/01-hardware.md) | 장비·슬롯·메모리·저장장치·네트워크, 확인할 것, 전원, 가격 |
| [02 모델과 배치](docs/02-model-placement.md) | V4.1 구조, 장치별 형식, VRAM·램·SSD 배치, 적중률 |
| [03 엔진 (tuff)](docs/03-engine.md) | 스레드 배치, 한 층 실행 흐름, 캐시·CPU 레인·동기화·DMTP·프리필·KV·서버, 품질 관문 |
| [04 성능](docs/04-performance.md) | 토큰 시간 식, 몬테카를로, 지연 예산, p150a 재평가, FITQ, 긴 문맥·프리필, 라우팅 재생, Spark 비교, 위험 목록 |
| [05 로드맵](docs/05-roadmap.md) | 실측 순서, 하드웨어 단계, 엔진 구현 9단계, 다음 모델 Step 5 |

**상세 자료:** [전문가 캐시 설계](docs/details/expert-cache.md) · [CX3 GPU RDMA 포팅](docs/details/cx3-gdr-port.md) · [커뮤니티 사례](docs/details/community-cases.md) · [실측 데이터](docs/details/measurements.md) · [Step 5](docs/details/step5.md)

이전 판 문서는 [docs/archive](docs/archive/)에 그대로 남겨 두었다.

## 출처

- 실측: tuff [results/ds_trace.md](https://github.com/bmk-keyeast/tuff/blob/main/results/ds_trace.md)(공식 `inference/model.py`를 CPU로 스트리밍 실행), [results/ds_fp4.md](https://github.com/bmk-keyeast/tuff/blob/main/results/ds_fp4.md)
- 참고 엔진: [VoltaXceed](https://github.com/wjsghk7664/VoltaXceed), [Strata](https://github.com/Niko1221/Strata), [Basalt](https://github.com/jesdga95/basalt)
- 가격: 사용자가 보는 시엔위(闲鱼) 가격이다. 검색한 가격이 아니다.
