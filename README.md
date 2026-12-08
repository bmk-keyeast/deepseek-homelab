# deepseek-homelab

중고 서버 2대와 GPU·가속기를 섞어 **DeepSeek-V4.1-Flash-1017**을 집에서 돌리는 하드웨어 구조와 최적화 방법.
추론 엔진 자체(C++ / CPU·tt-metal·CUDA 백엔드)는 [tuff](https://github.com/bmk-keyeast/tuff)에서 만든다. 이 저장소는
**무엇을 사서 어디에 꽂고, 엔진이 그 위에서 무엇을 해야 빠른가**만 다룬다.

| 문서 | 내용 |
|---|---|
| [docs/hardware.md](docs/hardware.md) | 장비, 슬롯 배치, 단계별 구매 순서, 예산 |
| [docs/engine-architecture.md](docs/engine-architecture.md) | **tuff 최종 엔진 구성**: 노드·스레드·데이터 배치, 한 스텝 실행 순서, 캐싱·동기화·DMTP·프리필·KV·서버·품질 관문, 참고 엔진에서 가져온 것, 구현 순서 |
| [docs/optimization-plan.md](docs/optimization-plan.md) | **통합 최적화 계획**: 병목 순서(콜드 경로 → 동기화 → 핫 경로 → dense), p150a 활용, 하드웨어 변경, 누적 효과, 엔진에 필요한 것 |
| [docs/optimization.md](docs/optimization.md) | 장치별 가중치 형식, 전문가 캐시 정책, 동기화, MTP, Engram, 1GB 페이지, 카드별 커널 요령 |
| [docs/measurements.md](docs/measurements.md) | GitHub Actions에서 실제 가중치로 잰 값과 속도 모델 |
| [docs/step5.md](docs/step5.md) | **추후 구동 예정 모델** StepFun Step 5: 구조, 크기, 홈랩 적재 조건, 예상 속도 |
| [docs/hot-expert-adapt.md](docs/hot-expert-adapt.md) | **전문가 캐싱·CPU 오프로딩 설계 (VoltaXceed 방식)**: Strata·VoltaXceed·Basalt 비교, 바이트당 가치 시장, 3등급 링크 스케줄러, 청크 CPU 레인 + GPU 폴백 |
| [docs/community-cases.md](docs/community-cases.md) | 커뮤니티 검증 사례(NVMe prefix 캐시, 혼합 비트 KLD, DMTP, MI50 Strata, VoltaXceed)와 tuff 적용안. V100 언락은 하지 않음 |
| [docs/storage-network.md](docs/storage-network.md) | 새 조건 점검: 팔로워 2686 v4·DDR3-2133, SATA 전용(Engram·prefix), CX3 지연·소켓 건너기, 팔로워 핫 캐싱 |
| [docs/cx3-gdr-port.md](docs/cx3-gdr-port.md) | CX3 Pro(544+FLR)로 최신 커널 GPU RDMA: mlx4 dma-buf 패치, ROCm 내보내기, 검증 순서 |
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

## 양자화·용량·VRAM/램 배치

### 구성 요소별 형식과 용량

| 구성 요소 | 원본 형식 | 장치별 저장 형식 | 용량 | 위치 |
|---|---|---|---:|---|
| routed 전문가 15,360개 (543.7G 파라미터) | FP4 e2m1 + 32개마다 e8m0 스케일 (4.25비트) | CPU·NVIDIA·MI50: **FP4 원본**(무손실, 표 조회/half2 언팩) · p150a: FP4 직접 풀기 커널(무손실), 커널 전엔 BFP4(19.9MB/개, 14.5dB) | **288.8GB** (개당 18.8MB) | VRAM 36.6% · 램 63.4% |
| dense (attention·공유 전문가·라우터·LM head, 토큰당 7.3G) | FP8 | 4060 Ti FP8 네이티브 · V100·MI50 FP8 저장 후 커널에서 풀기 · p150a BFP8 (LM head 등 일부 BFP4 허용, full attention은 BFP8) | 약 7.3GB | 리더 GPU 4장에 대역폭 비율로 분할 |
| 라우터·인덱서 | FP8 | p150a SRAM 상주 BFP8 | 약 83MB | p150a SRAM 180MB |
| DSpark MTP 헤드 (3층) | 원본 | 원본 | 5.6GB | p150a |
| DMTP 블록 초안 (DFlash2급, 5층 내외) | 직접 학습 | BF16/FP8 | 약 1.5GB (추정) | p150a |
| KV·작업공간·런타임 | | | 약 7GB | 장치마다 약 1GB (4060 Ti는 프리필용 2GB) |
| Engram (1·14층 n-gram) | FP8 | 그대로 | 196GB | 리더 NVMe 1장(DRAM 있는 TLC 또는 옵테인 SSD, CPU1 x8). 미래: CPU1 DCPMM App Direct |
| 체크포인트 전체 | | | 약 510GB | |

### VRAM 128GB 배치

| 장치 | VRAM | 전문가 외 | 전문가 몫 | 전문가 수 |
|---|---:|---|---:|---:|
| p150a | 32GB | dense 1.1 + MTP 5.6 + DMTP 1.5 + 작업 1 | 22.8GB | 1,212 |
| V100 | 16GB | dense 2.0 + 작업 1 | 13.0GB | 691 |
| MI50 #1 · #2 (리더) | 16GB × 2 | dense 2.1 + 작업 1 (장당) | 12.9GB × 2 | 686 × 2 |
| MI50 #3 · #4 (팔로워) | 16GB × 2 | 작업 1 (장당) | 15.0GB × 2 | 797 × 2 |
| 4060 Ti | 16GB | 작업·프리필 2 | 14.0GB | 744 |
| **합계** | **128GB** | 22.4GB | **105.6GB** | **5,617 (36.6%)** |

전문가는 통째가 아니라 노드 안 GPU에 대역폭 비율로 행 분할해 담는다(위 수는 용량 환산). 어떤 전문가를 VRAM에 둘지는 섞은 프로필 + 도메인 프로필로 고른다.

### 램 배치 (1GB 페이지, 소켓별 `mbind`)

| | 리더 CPU2 | 팔로워 소켓1 + 소켓2 | 합계 | 램 전문가 | 부족 |
|---|---:|---:|---:|---:|---:|
| 지금 (DDR4 64GB) | 56GB (2,978개, 19.4%) | 120GB (6,382개, 41.5%) | 176GB | 9,360 / 필요 9,743 | **383개, 7.2GB (2.5%)** |
| DDR4 16GB×2 추가 (96GB) | 63GB 사용 / 88GB (3,361개, 21.9%) | 120GB (6,382개, 41.5%) | 183GB 사용 / 208GB | 9,743 | 없음, 여유 25GB |

- OS·런타임 몫으로 노드당 8GB를 뺐다. 콜드 전문가는 소켓 세 개에 행 분할하므로, 각 소켓의 몫은 그 소켓의 램 용량을 넘을 수 없다.
- **DDR4를 사기 전엔 가장 드문 전문가를 낮은 비트로 둔다.** 7.2GB를 줄이려면 사용 빈도 하위 약 810개(5.3%)를 2.25비트로,
  또는 약 1,310개(8.5%)를 3비트로. 품질 손해는 사용량 가중이라 가장 싸다. NVMe로 밀어내지는 않는다(미스 1회 약 6ms).

### 한눈에 보는 비율

| | VRAM | 램 | SSD (SATA) |
|---|---:|---:|---:|
| routed 전문가 (288.8GB) | 36.6% (105.6GB) | 63.4% (183GB) | 0% |
| dense·라우터·MTP·초안 | 100% | 0% | 0% |
| Engram (196GB) | 0% | 0% | 100% |
| 토큰당 전문가 적중 (VRAM, 섞은 프로필) | 영어 약 87% · 한국어 약 93% · 코드 약 82% | 나머지 | 0 |

## 결론 요약

- **구성:** HR630X(리더, CPU2만 사용) + X99-T8D(팔로워), CX3 FDR 직결. **2070S는 MI50으로 교체한다.**
  VRAM = p150a 32 + V100 16 + MI50 16 × 4 + 4060 Ti 16 = **128GB**, 램 64 + 128 = **192GB**.
- **K200은 사지 않는다.** 같은 돈이면 MI50이 같거나 빠르고, 검증 위험·정수 전용 백엔드·INT4 손실·호출당 34.8µs 고정 비용이 없다.
- **예상 속도는 엔진에 달렸다 (MTP 없음, 영어 / 한국어 / 코드):**
  - 전문가를 통째로 배치하고 동기화가 왕복 75µs면 **36 / 41 / 32 t/s**.
  - 콜드·핫 전문가를 행 단위로 쪼개 읽으면 53 / 59 / 47, 동기화까지 6ms로 맞추면 **62 / 72 / 55**, DDR4 2장을 더하면 65 / 74 / 59.
  - 원래 예측(MI50 3장 65~78 t/s)은 샤딩·동기화가 완벽하다는 전제의 값이다. 근거: [docs/redteam.md](docs/redteam.md).
- **MTP 적용 최종 예상 (DMTP, 영어 / 한국어 / 코드):** 최악 37 / 46 / 60, 중간 66 / 86 / 107, 최상 89 / 117 / 143 t/s. 아래 [최종 예상 TPS](#최종-예상-tps-mtp-적용).
- **큰 폭 상승 후보 (최상 기준 MTP 없음 67 → 87 t/s, DMTP 영어 89 → 130):** HR630X CPU1에 램을 채워 네 번째 콜드 풀, 콜드 전문가만 2.25비트,
  캐시 인지 라우팅(옵트인). 동기화를 2~3ms까지 줄이면(라우터 복제, 밀어 넣기만, 동적 배리어) MTP 없이 약 111~125 t/s(영어). [optimization-plan](docs/optimization-plan.md) 2.8~2.10, 3.12~3.16.
- **커뮤니티 검증 사례를 엔진에 반영한다:** NVMe 영구 prefix 캐시(150K 복원 2.6초 vs prefill 58.6초 사례), Responses 방식 대화 이어가기,
  전문가별 혼합 비트 + KLD 관문, 한국어를 섞은 DMTP 드래프터. V100 HBM 클럭 언락은 하지 않는다. [docs/community-cases.md](docs/community-cases.md).
- **최종 엔진 구성:** [docs/engine-architecture.md](docs/engine-architecture.md). VoltaXceed 방식이 우리 구성에서 분할 자체로 더 빠르지는 않다(±1~3%, `sched_cmp.py`).
  고른 이유는 교체 시점 제어·꼬리 지연 차단·풀 속도 반영·교체 안전성이다. 큰 이득은 행 분할(+47%)과 동기화에서 나온다.
- **전문가 캐싱·CPU 오프로딩은 VoltaXceed 방식으로 한다:** 창마다 층별로 CPU/GPU 분할을 비용으로 풀고(WaterFill), 임계 경로 시간 기준 바이트당 가치로 VRAM을 배분하며,
  CPU는 64뉴런 청크로 나눠 마감을 넘긴 청크는 GPU가 가져간다. 창 임대로 교체 안전을 보장한다. [docs/hot-expert-adapt.md](docs/hot-expert-adapt.md).
- **1순위 병목은 콜드 전문가 미스다.** 미스 하나를 소켓 하나가 0.42~0.48ms 동안 혼자 읽는다(메모리 대역폭 병목). 2순위는 층당 동기화.
  할 일의 순서: [docs/optimization-plan.md](docs/optimization-plan.md).
- **p150a는 decode 대역폭보다 프리필·제어 경로(라우터·인덱서 SRAM 상주, L1 도어벨)·가장 큰 핫 캐시로 쓴다.**
- **용량:** FP4 원본이면 VRAM에 전문가 약 37%(5,745개)만 들어가고, 램까지 합쳐 약 5GB가 모자란다.
  가장 드문 전문가를 낮은 비트로 두거나 DDR4 2장(+32GB)을 더한다.
- **가장 큰 변수는 프로필이다.** 다른 도메인의 사용 빈도로 전문가를 배치하면 균등 배치보다도 나쁘다
  (VRAM 46%에서 39~59%). 같은 도메인 프로필이면 91~96%.
- **모든 속도는 모델값이다.** tuff에는 아직 DeepSeek 디코드 경로·HIP 백엔드·RDMA·도어벨 동기화가 없다.

## 최종 예상 TPS (MTP 적용)

영어 / 한국어 / 코드, t/s. 초안 수는 도메인마다 가장 빠른 값을 고른다(괄호). 계산: [scripts/redteam/mtp.py](scripts/redteam/mtp.py).

| 시나리오 | 가정 | MTP 없음 | DSpark (기본 MTP) | **DMTP (DSpark 첫 토큰 + DFlash2급 블록)** |
|---|---|---|---|---|
| **최악** | 샤딩 없음, 동기화 12ms, dense 노드 순차, 수락률 실측의 80% (샘플링·작은 표본), V4.1용 블록 초안 효과 없음 | 31 / 36 / 28 | 37 / 46 / 56 (2 / 3 / 4) | **37 / 46 / 60** (2 / 4 / 6) |
| **중간** | 콜드·핫 행 샤딩, 동기화 9ms, 수락률 실측의 90%, DMTP 추가 토큰 +10% | 53 / 59 / 47 | 64 / 82 / 96 (2 / 3 / 4) | **66 / 86 / 107** (2 / 4 / 5) |
| **최상** | 행 샤딩, 동기화 5.5ms (호스트 슬롯 + 같은 소켓 P2P + CX3 GDR), DDR4 16GB×2, greedy 실측 수락률, DMTP 추가 토큰 +20% | 67 / 77 / 60 | 84 / 107 / 125 (2 / 3 / 4) | **89 / 117 / 143** (2 / 4 / 4) |

- **검증 토큰이 늘면 층당 고유 전문가도 는다** (1개 6.0 → 3개 12.8 → 5개 18.1 → 7개 22.9). 이 시스템에선 콜드 미스가 1순위 병목이라
  긴 블록이 그대로 이득이 되지 않는다. 산문은 초안 2개가 최적이고, DMTP의 이득은 수락률이 높은 코드에서 주로 나온다.
- **DMTP**([논문](https://arxiv.org/abs/2611.37561)): 모델의 MTP 헤드가 블록의 첫 토큰을 그리고 DFlash 계열 초안이 나머지(기본 6개)를 한 번에 채운다.
  Qwen3.6-35B-A3B에서 DFlash 대비 수락 길이 +10.7~28.3%, 처리량 +17~24% (T=1.0). DFlash2(Inco AI)는 이 논문의 비교 기준이자 Qwen3.8-Next용 DMTP의 출발 체크포인트다.
- **DeepSeek-V4.1용 DMTP·DFlash2 초안은 공개된 게 없다. 직접 학습해야 한다.** V4-Flash에선 그냥 DFlash가 Hyper-Connection 때문에
  수락 길이 2.14로 기본 MTP(3개 2.93)보다 낮았고, HC를 반영한 HyperDFlash가 3.69였다([HyperDFlash](https://arxiv.org/abs/2606.26744), T=0).
  V4-Flash용 DFlash 초안은 [RedHatAI](https://huggingface.co/RedHatAI/DeepSeek-V4-Flash-speculator.dflash) 등이 있지만 V4.1·HC 대응은 확인 필요.
- 초안 비용: DSpark 0.4ms + 초안당 0.3ms, DMTP 1.5ms(MTP 1회 + DFlash 1회). DMTP 토큰/스텝은 4.3에서 자른다(HyperDFlash 최고 벤치값).
- **모든 값은 모델값이다.** DSpark 수락률 표본이 작고(텍스트당 수십 위치) greedy만 쟀다. 샘플링(T>0)이면 최악 쪽에 가깝다.

## 추후 구동 예정 모델: StepFun Step 5

정식판은 2026-12-01 API 전용으로 나왔고 가중치는 공개 예정이다. 공개된 Preview와 구조가 같다고 보고 계산했다. 상세: [docs/step5.md](docs/step5.md).

- 600B / 활성 27B, 92층(MoE 88층 × 352개 중 8개, 전문가 18.87M), MTP 3층, 1M 컨텍스트. NVFP4 전문가 329GB + FP8 비전문가 13.3GB.
- **HR630X CPU1에 DDR4 64GB 이상이 있어야 올라간다** (지금은 램 48GB 부족).
- 예상 (MTP 3층, 영어 / 한국어 / 코드): 낮음 33 / 41 / 46, 최상 47 / 58 / 69, 극한 84 / 94 / 140 t/s. V4.1의 약 절반이다.
  층이 92개라 동기화 최적화가 V4.1보다 더 중요하다.

## 출처

- 실측: tuff의 [results/ds_trace.md](https://github.com/bmk-keyeast/tuff/blob/main/results/ds_trace.md)
  (공식 `inference/model.py`를 CPU로 스트리밍 실행), [results/ds_fp4.md](https://github.com/bmk-keyeast/tuff/blob/main/results/ds_fp4.md)
- 가격: 사용자가 보는 시엔위(闲鱼) 가격. 검색 가격이 아니다.
- 배치·커널 아이디어 일부는 Gemini의 정리를 검토해 반영했다. 실측과 어긋난 부분은 각 문서에 고쳐 적었다.
