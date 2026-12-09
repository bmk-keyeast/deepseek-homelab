# 03 엔진 (tuff)

이 저장소의 하드웨어에서 V4.1을 돌리는 [tuff](https://github.com/bmk-keyeast/tuff)의 설계다. VoltaXceed·Strata·Basalt의 소스와 문서를 보고 정했다. 수치는 모델값이다.

## 1. 구조

```mermaid
flowchart LR
  subgraph L[리더 HR630X]
    direction TB
    SRV[HTTP 서버<br/>Responses · lang-guard] --> SCH[스케줄러<br/>창 R행 · 수락/커밋]
    SCH --> HUB[허브 CPU2<br/>도어벨 · 부분합 · 시장 결정]
    HUB <--> LG[GPU 4장<br/>dense TP · attention · KV<br/>핫 전문가 행]
    HUB <--> LC[CPU 레인 CPU2<br/>콜드 청크]
    ENG[Engram<br/>NVMe → 미래 DCPMM] --> LG
  end
  subgraph F[팔로워 X99-T8D]
    direction TB
    FHUB[팔로워 허브<br/>부분합 1메시지] <--> FG[GPU 3장<br/>핫 전문가 행]
    FHUB <--> FC[CPU 레인<br/>소켓1 · 소켓2]
  end
  HUB <-->|CX3 RDMA<br/>층당 부분합 1회| FHUB
```

- **dense·attention·KV는 리더 GPU**가 맡는다. 전문가는 두 노드에 **행 단위로 쪼개** 둔다.
- 노드 사이에는 층당 라우팅 id와 부분합만 오간다. 가중치는 노드를 건너지 않는다.

## 2. 스레드 배치

| 위치 | 구성 요소 | 코어 |
|---|---|---|
| 리더 CPU2 | **허브**: 도어벨 폴링, 부분합(AVX-512), 라우팅 id 수집·인기도, 시장 결정 | `isolcpus` 2개 (SMT 형제 끔) |
| 리더 CPU2 | CPU 레인 작업자 (콜드 청크) | 8~10 |
| 리더 CPU1 | (계획) CPU1 풀 작업자. 결과만 UPI로 CPU2 슬롯에 | 8~10 |
| 리더 | 장치별 발행 스레드 (p150a, V100, MI50 × 2) | 장치당 1 |
| 리더 | I/O: Engram 읽기, prefix 캐시 쓰기 | 2 |
| 리더 | HTTP 서버, 토크나이저, 시장 보충 계획 | 나머지 |
| 팔로워 소켓1 | 팔로워 허브 (NIC 소켓), CPU 레인 작업자, 발행 스레드(4060 Ti, MI50 #4) | |
| 팔로워 소켓2 | CPU 레인 작업자, 발행 스레드(MI50 #3) | |

지터를 없애려고 `nohz_full`, `rcu_nocbs`, `irqaffinity`, `pcie_aspm=off`, `intel_idle.max_cstate=0`을 쓰고, GPU 클럭을 고정하고, 작업자는 스핀 대기를 한다.

## 3. 한 스텝 실행 흐름

창 = 확정 토큰 1개 + 초안 R−1개. 모든 상태 쓰기(KV, 인덱서 키, MTP 상태)는 스크래치 슬롯에 하고, 수락된 토큰만 커밋한다.

```mermaid
sequenceDiagram
  participant S as 스케줄러
  participant G as 리더 GPU
  participant H as 리더 허브
  participant C as CPU 레인 (3소켓)
  participant F as 팔로워 GPU·허브
  S->>S: 시장 임대 획득 · 초안 생성(MTP + 블록 드래프터)
  S->>H: 토큰 확정 → Engram 읽기 시작(0층 뒤에 숨김)
  loop 층 0..39
    G->>G: attention + 인덱서 (리더 노드 안 배리어만)
    G->>H: 라우터(복제본) top-6 id
    H->>F: id (한 방향)
    par MoE
      G->>G: 상주 전문가 행 계산
      C->>C: 미스 전문가 청크 클레임·계산
      F->>F: 상주 행 + 팔로워 CPU 레인
    end
    Note over C,G: 마감(예측 × 2.0 + 50µs)을 넘긴 청크는 같은 노드 GPU가 가져감
    F->>H: 부분합 1메시지 (RDMA)
    H->>G: 합산 결과를 GPU VRAM에 밀어 넣기
  end
  S->>S: 엄격 수락 → 커밋 → 임대 해제 → 에포크 진행
  Note over H,C: 창 사이 CPU 풀이 놀 때 시장 보충(최대 8개)
```

## 4. 전문가 캐시와 CPU 레인

**VoltaXceed(VX) 방식**이다. 상세 설계와 Strata·Basalt 비교는 [details/expert-cache](details/expert-cache.md)에 있다.

| 부분 | 결정 |
|---|---|
| 콜드 경로 | 미스는 **CPU가 그 자리에서 계산**한다. GPU로 당겨오면 PCIe 1.6~2.9ms가 걸리고, 같은 소켓 DRAM도 읽는다. CPU 레인은 행 분할로 약 0.15ms다 |
| 청크 | 64뉴런 청크(약 0.52MB, 전문가당 36개)를 작업자가 exactly-once로 가져간다. **청크 = 행 조각**이고 소켓을 넘어 훔치지 않는다 |
| GPU 폴백 | 마감(예측 × 2.0 + 50µs)이 지나면 남은 청크를 **같은 노드 GPU**가 가져간다. OS 지터 하나가 층 전체를 붙잡지 못한다 |
| VRAM 배분 | 가치 = 사용 확률 × 아끼는 시간 × 임계 경로 비율(ρ) ÷ 바이트. 행 분할이라 아끼는 시간은 전문가마다 같으므로, **핫한 순서로 채운다** |
| 영역 | 정적(섞은 프로필 + 도메인 프로필, 봉인) + 이동(20~30%) + 다음 층 선반입 링 |
| 인기도 | ARC식 두 시간축(16창 / 1,024창). 순수 LRU는 금지(주제 전환에서 81.5%로 정적 배치 88.6%보다 나쁨) |
| 링크 스케줄러 | 등급 0 즉시 당기기, 등급 1 다음 층 예측 선반입(HC 평균 게이트), 등급 2 보충(rent × 1.25 초과, 창당 최대 8개) |
| 교체 시점 | **CPU 풀이 놀 때만.** 교체 복사도 같은 DRAM을 읽기 때문이다. 가격은 링크가 아니라 DRAM 대역폭으로 매긴다 |
| 안전 | 창 임대·에포크. 읽히는 동안의 슬롯은 덮어쓰지 않는다 |
| 두 노드 | 적중은 **두 노드 GPU가 모두 자기 몫 행을 가질 때만** 성립한다. 시장 결정은 리더 허브가 하나로 내리고, 각 노드는 자기 램에서 자기 행만 복사한다 |
| 캐시 인지 라우팅 | 옵트인. 품질 관문을 통과할 때만 켠다(Strata도 반복 루프 문제로 기본 끔) |

**VX 방식이 더 빠른가?** 분할 규칙 자체로는 ±1~3%다. 우리 구성에서는 VX의 분할 표(WaterFill)도 Strata 규칙도 "전부 CPU"를 고른다. 차이는 교체 시점(1~3%)과 꼬리 지연(1~2%)에서 난다. 그래도 VX를 고른 이유는 손으로 맞출 값이 없고, 창 크기나 링크가 바뀌면 다시 풀어 주고, 교체 안전이 보장되기 때문이다. 큰 이득은 행 분할(+47%)과 동기화에서 나온다(`scripts/redteam/sched_cmp.py`).

## 5. 동기화

| 방법 | 내용 |
|---|---|
| 호스트 허브 도어벨 | 각 장치가 부분합 하나(게이트 가중치를 미리 곱해 합친 벡터)를 허브 핀드 슬롯에 쓰고 64B 카운터를 올린다. 허브는 `isolcpus` 코어에서 폴링한다 |
| 밀어 넣기만 | 허브가 결과를 GPU VRAM에 직접 쓰고(대형 BAR, NT store), GPU는 자기 VRAM을 폴링한다. PCIe 읽기가 없다 |
| 왕복 줄이기 | 라우터를 모든 GPU에 복제해 층당 왕복 3회를 2회로 줄인다. attention 배리어는 리더 노드 안에서만 하고, 노드 간은 층당 MoE 합산 1회다 |
| P2P·RDMA | 같은 소켓 MI50끼리는 P2P 사전합(gfx906 PCIe P2P가 죽는다는 보고가 있어 호스트 슬롯 대체 경로를 항상 둔다, [12절](#12-mi50-커널-gfx906)), 노드 간은 CX3 GPU RDMA(받는 쪽 VRAM), 그 밖은 호스트 슬롯 |
| 참가자 | 층마다 일을 받은 장치만 기다린다. 장치마다 영속 커널 + 발행 스레드 하나 |
| p150a | 호스트가 Tensix L1 슬롯에 직접 쓰고, 상주 커널이 폴링한다. 라우팅·인덱서 top-k는 SRAM에서 끝낸다 |

목표는 노드 안 왕복 5~8µs, 노드 간 12~15µs, 토큰당 동기화 2~3ms다.

## 6. Engram 경로

- 토큰이 확정되는 순간 해시 id로 읽기를 건다. 1층 읽기는 0층 계산(약 0.4ms) 뒤에 숨기고, 14층 읽기는 13개 층 뒤에 숨긴다.
- 초안 토큰의 Engram 행은 드래프터가 토큰을 내는 즉시 읽기를 건다.
- **지금:** 리더 NVMe에서 `io_uring` + `O_DIRECT`로 읽고, 버퍼는 CPU2 램에 둔다. 자주 쓰는 행은 램 캐시에 둔다.
- **미래:** CPU1 DCPMM App Direct(`ndctl` fsdax/devdax)를 `mmap`해서 load와 소프트웨어 프리페치로 바로 읽는다. I/O 경로가 없어진다.

## 7. 추측 디코딩

| 항목 | 결정 |
|---|---|
| 방식 | **DMTP**: 네이티브 MTP가 첫 토큰을 내고, 블록 드래프터가 그 토큰을 문맥에 붙여 나머지를 병렬 예측 |
| 수락 | **엄격 무손실이 기본.** 느슨한 수락은 옵트인 + 손실 기록 |
| 초안 형태 | 체인 + 신뢰도 컷(초안 확률 0.5 미만에서 끊기). 트리는 2단계 |
| 초안 길이 | 미스 예측과 연동. 산문 1~2, 코드 3~4에서 시작 |
| R 버킷 | 창 행 수 {2, 4, 8, 16}별로 그래프·분할 표를 따로 둔다 |
| 공짜 초안 | 토큰 재활용, N-gram 접미사 일치 |
| 드래프터 | V4.1용 공개본이 없다. 하이퍼커넥션을 반영해 직접 학습하고, **한국어 데이터를 처음부터** 섞는다. MoE를 쓰면 상위 32개 전문가만 |

## 8. 프리필

- **p150a가 주력**이다(BFP8 텐서 연산). 긴 프롬프트는 청크로 나눈다. 많은 토큰이 라우팅된 전문가는 GPU로 흘려 계산하고, 소수 토큰만 쓰는 전문가는 CPU 풀이 계산한다.
- 디코드와 프리필 청크를 섞어 돌린다(TTFT 가중 선택).
- 프리필 중에 드래프터용 은닉 상태 탭을 같이 저장한다.
- V100은 FP16 텐서코어 hi+lo 두 번 정확 GEMM을 기본으로 쓴다.

## 9. KV·prefix·서버

- **KV 페이지 풀:** 64토큰 단위, 참조 카운트 + Copy-on-Write. KV는 리더 GPU에 두며, 200K 토큰이 0.64GB다. FP8 KV는 옵션이다.
- **prefix 캐시:** Radix(VRAM/램) → NVMe 영구 계층(블록 해시 체인, 압축 KV + 인덱서 키). 150K 프롬프트 복원 약 0.2초가 목표이고, 같은 길이를 prefill하면 약 58초다.
- **서버:** OpenAI 호환 + `/v1/responses` + `previous_response_id`, SSE, 도구 호출, 취소. `--lang-guard auto`는 한국어·영어 프롬프트에서 다른 문자 토큰을 막는다.

## 10. 정밀도와 품질 관문

| 모드 | 내용 |
|---|---|
| `exact` | Exact 등급 커널만(커널 단위 KL ≤ 0.001). 엄격 수락 |
| `reproducible` | 배치·창 구성이 바뀌어도 바이트 단위로 같은 출력 |
| `default` | Exact + 승인된 Lossy. 손실 옵션은 모델 단위 관문 통과 시에만 |

- 모델 단위 관문: 원본 FP4 대비 KLD ≤ 0.03, top-1 ≥ 95%. 패널은 영어·한국어·코드·도구 호출이다.
- 요청마다 켜진 손실 옵션을 로그에 남긴다.

## 11. 측정·계획·드라이버

- **시작 시 측정**(캐시, `--remeasure`): 장치별 대역폭, PCIe, 소켓별 램 대역폭 곡선, NUMA, IRQ, NVMe, RDMA 왕복.
- **계획기:** 측정값으로 VRAM 예산, 행 분할 비율(노드·소켓·GPU), 작업자 수, 분할 표를 만든다. 실행 중 드리프트가 보이면 다시 계획한다.

| 장치 | 스택 |
|---|---|
| V100 · 4060 Ti | **CUDA 12.8/12.9 + 독점 드라이버 R580 계열** (CUDA 13부터 sm_70 제외, nvidia-open 미지원) |
| MI50 | ROCm 6.4.x와 커뮤니티 7.14 gfx906 빌드를 둘 다 재고 하나로 고정. 커널 기준선은 Strata gfx906 포크와 llama.cpp gfx906 포크(furnace). 상세는 [12절](#12-mi50-커널-gfx906) |
| p150a | tt-metal 고정 버전 |
| CX3 | 최신 커널 inbox mlx4 + dma-buf 직접 패치 ([details/cx3-gdr-port](details/cx3-gdr-port.md)) |

## 12. MI50 커널 (gfx906)

MI50은 GPU 7장 중 4장이고 리더 dense도 맡는다. 실효 대역폭 가정(현재 55%)에 따라 최상 시나리오가 이만큼 움직인다(`scripts/redteam/mi50_sweep.py`, 영어 / 한국어 / 코드 t/s).

| MI50 실효 대역폭 | MTP 없음 | DMTP |
|---|---|---|
| 15% (층마다 커널을 띄우는 배치 1 상태) | 55.9 / 60.9 / 51.8 | 78.1 / 98.1 / 134.2 |
| 30% | 61.8 / 68.6 / 56.4 | 84.1 / 109.5 / 141.7 |
| **55% (현재 가정)** | 68.6 / 77.8 / 61.6 | 90.8 / 120.3 / 149.2 |
| 75% | 72.4 / 83.1 / 64.5 | 94.4 / 126.3 / 153.1 |
| 85% (재배치 커널 목표) | 73.9 / 85.3 / 65.7 | 95.8 / 128.7 / 154.6 |
| 85% + 층마다 고정 비용 30µs | 71.1 / 80.0 / 64.1 | 94.7 / 126.6 / 154.5 |

올리면 +4~10%, 못 만들면 −16~22%다. 병목이 콜드 CPU 경로와 동기화라 위쪽 이득은 작고 아래쪽 손해가 크다. 목표는 최고 대역폭보다 **층마다 실행 지연에 묶이지 않는 것**이다. 층마다 MI50 한 장이 읽는 양은 약 16MB(약 20µs)라 커널 실행 한 번(수~십수 µs)이 그대로 손해가 된다.

### 12.1 커뮤니티에서 확인된 것

| 기법 | 근거 | tuff 적용 |
|---|---|---|
| 로드할 때 가중치를 wave64 연속 읽기 형태로 재배치 | furnace 포크: 원래 배치 HBM 약 58% → 재배치 약 89% (측정 방법 미공개) | FP4 원본 순서만 바꾸므로 무손실. e8m0 스케일을 데이터 옆에 끼워 한 스트림으로 읽는다 |
| `dwordx4` 로드 | gfx906 위키: 약 870GB/s (`dword` 약 814) | 기본 |
| DPP·`ds_swizzle` 리덕션 | DPP 약 1780 Gxchg/s, LDS 약 906 | wave 안 합산은 DPP |
| 독립 누산기 (ILP) | `sdot4` 직렬 약 22 TOPS, ILP4 약 44 TOPS | 펼치기 4 이상 |
| 실행 오버헤드 제거 | HIP graphs +8~10% (주장, 미검증) | 영속 커널 (12.3), graphs는 대체 경로 |
| PCIe P2P | furnace·turbo: "HIP 런타임 안에서 죽는다" / gfx906-hub: 된다는 가이드 | `mi50-p2p-check.sh`로 확인, 안 되면 호스트 슬롯 |
| ROCm 7.x | gfx906용 rocBLAS 커널 없음 (furnace). 커뮤니티 7.14 빌드는 gfx906 지원 | decode·프리필 GEMM 모두 자체 커널이라 rocBLAS 불필요 |
| vBIOS·ECC 혼용 | 한 장만 ECC 꺼진 vBIOS면 ROCm 오류 (Level1Techs) | 4장 vBIOS 통일, 원래 MI50 vBIOS |

### 12.2 FP4 전문가 GEMV

- **Exact 경로:** e2m1 니블의 `e1 e0 m` 3비트를 fp16 비트 9~11에, 부호를 비트 15에 놓으면 원래 값 × 2⁻¹⁴인 fp16이 된다(0.5는 서브노멀). 2¹⁴는 블록 e8m0 스케일에 합친다. 이어서 `v_dot2_f32_f16`, fp32 누산. 비트 연산만으로 LUT가 필요 없다.
  - 조건: `v_dot2_f32_f16`이 fp16 서브노멀을 그대로 처리해야 한다. 실물에서 CPU 기준값과 비트 단위로 비교한다.
- **Lossy 경로:** e2m1 × 2 = {0, ±1, …, ±12}는 int8에 정확히 들어가 `v_dot4_i32_i8`로 계산할 수 있다. 활성값 int8 양자화가 손실이라 Lossy 등록부에 둔다.
- **연산 예산:** 1TB/s를 다 쓰려면 dword(가중치 8개)당 VALU 연산을 약 30개 안에서 끝내야 한다(60 CU × 64 레인 × 1.725GHz ÷ 약 0.87TB/s ÷ 4B).
  - 디코드 1토큰: 언팩 약 6 + dot2 4 + 스케일 ≈ 11. 여유.
  - 검증 토큰 m개: 6 + 4m. **m = 5에서 약 27, m = 6부터 연산 병목.** 언팩 결과를 레지스터에 두고 m개 토큰에 재사용하고, m ≥ 5에서는 Lossy int8 경로를 고를 수 있게 한다. DMTP 초안 수 적응이 이 꺾임을 보게 한다.

### 12.3 영속 커널과 CU 분할

- decode 내내 장치마다 커널 하나가 떠 있고, VRAM의 도어벨 플래그를 시스템 범위 atomic(`__hip_atomic_load(..., __HIP_MEMORY_SCOPE_SYSTEM)`)으로 폴링한다. 허브는 밀어 넣기만 한다([5절](#5-동기화)).
- 리더 MI50 #1·#2는 dense와 전문가를 같이 한다. `hipExtStreamCreateWithCUMask`로 CU를 나누거나 메가커널 하나에 둘 다 넣는다. 둘 다 재서 고른다.
- 대체 경로: HIP graphs(`GGML_HIP_GRAPHS`류). 커뮤니티에 graph·`hipMalloc` 교착 보고가 있어 실행 중 할당은 하지 않는다.

### 12.4 클럭·전력

- 메모리 병목이라 sclk 1725 고정, mclk 기본 1000MHz(1024GB/s). furnace는 mclk 1125(HBM 오버클럭)를 쓰지만 안정성 위험이 있어 기본으로 하지 않는다.
- 전력 제한 225W와 300W의 t/s 차이를 잰다. 메모리 병목이면 손실이 거의 없고 발열·소음이 준다.

### 12.5 실물 측정 순서

1. 1장 `dwordx4` 스트리밍 GB/s (위키 약 870이 나오는지).
2. 재배치 FP4 GEMV, 16MB, m = 1·3·5·7. m = 1에서 스트리밍의 85% 이상이 목표, m이 커질 때 꺾이는 지점.
3. fp16 서브노멀 Exact 검증 (CPU 기준값과 비트 단위 일치).
4. 영속 커널 도어벨 왕복(µs) 대 층마다 커널 실행.
5. 같은 소켓 MI50끼리 P2P (`mi50-p2p-check.sh`).
6. ROCm 6.4.x 대 커뮤니티 7.14 빌드에서 1~5를 비교해 하나로 고정.

출처: [llama.cpp #31765](https://github.com/ggml-org/llama.cpp/issues/31765), [llamacpp-gfx906-furnace](https://github.com/sixvolts/llamacpp-gfx906-furnace), [llamacpp-gfx-906-turbo](https://github.com/arte-fact/llamacpp-gfx-906-turbo), [gfx906 위키](https://skyne98.github.io/wiki-gfx906/print.html), [gfx906-hub](https://github.com/hermesbradgharrison/gfx906-hub), [Level1Techs gfx906 포크](https://forum.level1techs.com/t/glm-and-i-created-a-llama-cpp-fork-optimized-for-amd-gfx906-mi50-mi60-radeon-vii-gcn-hip/254257), [unverbraucht/vllm-gfx906](https://hub.docker.com/r/unverbraucht/vllm-gfx906). 커뮤니티 수치는 대부분 작성자 자체 측정이다.

## 13. 모듈 구성

```
tuff/
├── probe/     하드웨어 측정·캐시
├── plan/      VRAM·램 예산, 행 분할 비율, 분할 표, 재계획
├── model/v41/ V4.1 참조 디코드 (압축 KV·인덱서·Engram·HC·라우팅·MTP), CPU FP32 기준
├── kern/      장치별 커널 + 등록부(Exact/Lossy): cuda_sm70, cuda_sm89, hip_gfx906, tt_bh, cpu_avx512, cpu_avx2
├── hub/       도어벨 슬롯, 부분합, 밀어 넣기, 노드 간 RDMA
├── offload/   시장, 스케줄러(등급 0/1/2), CPU 레인, 창 임대·에포크, 인기도
├── spec/      MTP·DMTP·토큰 재활용·N-gram, 수락, R 버킷
├── prefill/   청크 프리필, GPU/CPU 분담, 탭 캡처
├── kv/        페이지 풀, radix prefix, 영구 계층
├── engram/    NVMe io_uring 읽기 · DCPMM mmap 경로
├── serve/     HTTP(OpenAI·Responses), lang-guard
└── tools/     KL 패널, 프로필 생성, 벤치 세트
```

## 14. 참고 엔진에서 가져온 것

| 출처 | 가져온 것 | 안 가져온 것 |
|---|---|---|
| VoltaXceed | 바이트당 가치 시장, 3등급 링크 스케줄러, 청크 CPU 레인 + GPU 폴백, 창 임대, ARC 인기도, HC 예측기, 검증 창 스크래치, R 버킷, 커널 등급, 시작 시 측정, CoW KV + radix, lang-guard | 느슨한 수락 기본값, SSD 전문가 계층, FITQ 기본 형식 |
| Strata | 미스를 CPU가 그 자리에서 계산, 프리필 소수 토큰 전문가는 CPU, 캐시 인지 라우팅 기본 끔 | 고정 `pcie-frac`, 주기형 대량 교체, NVMe 전문가 스트리밍 |
| Basalt | 교체 수는 작게(12개가 96개보다 +15%), 창 수로 세는 결정성, 도메인 프로필 저장, FP8 KV 옵션, 드래프터 전문가 32개 | 피어 카드에 층 통째 배치, 캐시 인지 라우팅 기본 켬 |
| DGX sPLIce · gr8 | NVMe 영구 prefix, 노드 사이엔 작은 행 조회만 | 원격 드래프터, 원격 KV 노드 |

## 15. 하지 않는 것

- V100 HBM 클럭 언락.
- 느슨한 수락, 캐시 인지 라우팅을 기본값으로 쓰기.
- SSD로 전문가 밀어내기·스트리밍(NVMe 미스 1회 약 6ms, SATA 약 35ms).
- 주기형 대량 교체. 교체는 창당 최대 8개, CPU 풀이 놀 때만.
- 노드를 건너는 dense 텐서 병렬, 노드나 소켓을 건너는 가중치 읽기.
- CUDA 13 이상, nvidia-open 드라이버.
