# tuff 최종 엔진 구성

> 작성일: 2026-12-08. DeepSeek-V4.1-Flash-1017을 리더 HR630X + 팔로워 X99-T8D(VRAM 128GB, MI50 4장)에서 돌리는 [tuff](https://github.com/bmk-keyeast/tuff)의 최종 구조다.
> VoltaXceed·Strata·Basalt의 문서와 소스, 커뮤니티 사례([community-cases](../details/community-cases.md))를 보고 정했다.
> 수치는 모델값이며 하드웨어 실측은 아직 없다. 병목 순서와 개별 최적화는 [optimization-plan](optimization-plan.md), 캐시 상세는 [hot-expert-adapt](../details/expert-cache.md).

## 0. 한 장 요약

```
                 ┌──────────────── 리더 HR630X ────────────────┐            ┌──────── 팔로워 X99-T8D ────────┐
 HTTP 서버 ──▶   │ 스케줄러 · 창(R행) · 수락/커밋               │            │                                  │
 (Responses,     │ CPU2 허브: 도어벨 폴링 · 부분합 · 라우팅 카운트 │◀── CX3 ──▶│ 허브: 부분합을 먼저 합쳐 1메시지 │
  prefix 캐시)   │ GPU: p150a · V100 · MI50#1 · MI50#2           │   RDMA     │ GPU: MI50#3 · MI50#4 · 4060Ti    │
                 │   dense(TP) · attention · KV · 핫 전문가 행    │            │   핫 전문가 행만                  │
                 │ CPU 레인: CPU2 풀(+CPU1 풀) 콜드 전문가 청크  │            │ CPU 레인: 소켓1·소켓2 풀          │
                 │ NVMe(CPU1): Engram · KV prefix 영구 캐시      │            │                                  │
                 └──────────────────────────────────────────────┘            └──────────────────────────────────┘
```

- **dense·attention·KV는 리더 GPU**, 전문가는 두 노드에 **행 단위로 쪼개** 둔다. 노드 사이에는 층당 부분합·라우팅 id만 오간다.
- **전문가 캐싱·CPU 오프로딩은 VoltaXceed 방식**(바이트당 가치 시장, 3등급 링크 스케줄러, 청크 exactly-once CPU 레인 + GPU 폴백, 창 임대).
- **동기화는 호스트 허브 도어벨**(밀어 넣기만, 영속 커널).
- **추측 디코딩은 DMTP**(네이티브 MTP 첫 토큰 + 블록 드래프터), **엄격 무손실이 기본**.

## 1. VoltaXceed 방식이 더 빠른가

**짧은 답: 우리 구성에서 "CPU/GPU 분할 방식" 자체로는 차이가 거의 없다(±1~3%). VX 방식을 고른 이유는 속도보다 안정성과 확장성이다.**

### 1.1 공개된 비교

- VX 저장소에는 Strata·llama.cpp와의 **같은 조건 비교가 없다**. `sched.cpp`에 Strata 규칙을 정책 하나로 옮겨 두었을 뿐 A/B 수치는 없다.
- 채널의 [RTX 5050 비교](https://arca.live/b/aihomelab/188412917)는 VX가 높게 나왔지만, 작성자 스스로 "Strata는 5050 + 저램 + 윈도우 환경을 고려하지 않았다"고 했다. 램 32GB라 Strata가 NVMe 스트리밍으로 떨어진 조건이다.
- Basalt([#153](https://github.com/jesdga95/basalt/issues/153))는 Strata 대비 2×5070에서 150 vs 124 t/s를 보고했지만 캐시 인지 라우팅(출력이 바뀌는 옵션)을 켠 수치다.

### 1.2 우리 구성 시뮬레이션 ([scripts/redteam/sched_cmp.py](../../scripts/redteam/sched_cmp.py))

최상 시나리오, 홈 소켓 하나가 전문가를 통째로 계산하는 단순 모델(행 분할 없음)에서 방식만 바꿨다. 영어 / 한국어 / 코드, t/s.

| 방식 | MTP 없음 | 검증 4토큰 (스텝당) |
|---|---|---|
| 전부 CPU (= 우리 WaterFill이 고르는 답) | 47.4 / 59.1 / 40.7 | 30.2 / 39.5 / 25.0 |
| Strata 규칙 (`pcie-frac` 최소 0.10) | 47.2 / 58.7 / 40.3 | 30.2 / 38.8 / 24.7 |
| 교체 12개/토큰을 CPU 계산과 겹쳐 실행 | 45.7 / 57.9 / 39.0 | 29.4 / 38.0 / 24.4 |
| 교체 5개/토큰, CPU 풀이 놀 때만 (VX) | 47.6 / 59.0 / 40.6 | 30.2 / 39.1 / 25.3 |
| 작업자 정지 5%·300µs, 고정 분배 | 46.5 / 58.2 / 39.7 | 29.6 / 38.5 / 24.5 |
| 작업자 정지 5%·300µs, 청크 클레임 (VX) | 47.3 / 58.8 / 40.2 | 30.3 / 39.2 / 25.2 |

해석 (표본 잡음 약 ±1%):
1. **분할 규칙은 같은 답을 낸다.** 미스 하나를 CPU 풀이 0.28~0.42ms에 읽는 데 비해 PCIe로 당기면 1.6~2.9ms다. 게다가 당기는 바이트도 같은 소켓 DRAM을 읽는다. 그래서 WaterFill은 "전부 CPU"를 고르고, Strata 규칙도 층당 미스가 1~2개라 `floor(m × 0.10) = 0`으로 같아진다.
2. **교체를 언제 하느냐가 1~3%를 가른다.** 교체 복사도 같은 DRAM을 읽는다. 놀 때만 복사하는 VX 방식이 겹쳐 돌리는 방식보다 낫다. Basalt #278에서 교체 96 → 12개로 +15%가 나온 것도 같은 이유다.
3. **꼬리 지연에서 1~2%.** 작업자 하나가 OS·IRQ로 멈추면 고정 분배는 층 전체가 기다리고, 청크 클레임은 다른 작업자가 나머지를 가져간다. 정지 확률·길이는 가정값이라 실측으로 바꿔야 한다.
4. **진짜 큰 항목은 따로 있다.** 콜드 전문가 행 분할(2.1, 36 → 53 t/s로 +47%), 동기화(3.x), CPU1 풀(2.8)이다. 캐시 방식은 이 위에 얹는 1~5%급이다.

**그런데도 VX 방식인 이유:**
- 창 크기(R), 미스 수, 링크·CPU 속도가 바뀌어도 매 창 비용으로 다시 풀므로, 하드웨어나 MTP 설정이 바뀔 때 손으로 조정할 값이 없다.
- 가치가 µs 단위라 창 크기·링크·풀 대역폭이 바뀌어도 같은 식으로 비교된다. 풀 속도 차이(리더 DDR4 vs 팔로워 DDR3)는 콜드 행 분할 비율로 흡수하므로, VRAM 순위는 사실상 핫한 정도로 정해진다.
- 창 임대·에포크가 교체 중 데이터 경쟁을 원천 차단한다. 적응 캐시를 켜도 정확성 버그가 나지 않는다.
- 청크 단위 실행은 행 분할(2.1)과 같은 단위라 그대로 합쳐진다.

## 2. 참고 엔진에서 가져온 것

| 출처 | 가져온 것 | 가져오지 않은 것 |
|---|---|---|
| **VoltaXceed** | 바이트당 가치 이동 시장(정적·이동·선반입 링), WaterFill 분할 표, 3등급 링크 스케줄러(보충 rent×1.25, 창당 8개), 64뉴런 청크 exactly-once CPU 레인 + 마감(2.0×예측+50µs) GPU 폴백, 창 임대·에포크, ARC식 두 시간축 인기도, HC 평균 게이트 다음 층 예측기, 검증 창(R행 스크래치 → 수락분만 커밋), R 버킷별 그래프, 커널 등록부 Exact/Lossy 등급, 시작 시 하드웨어 측정·캐시, 64토큰 CoW KV 페이지 + Radix prefix 캐시, `--lang-guard`, 디스크 슬롯 상태 저장 | 기본값 느슨한 수락(`--relax 0.30`, 손실), SSD 전문가 계층·램 시장, 손실 꼬리 생략 정책, FITQ를 기본 형식으로 쓰기(V100에서 디코드 −21%) |
| **Strata** | CPU가 미스를 그 자리에서 계산하는 기본 구조, 프리필 때 소수 토큰이 라우팅된 전문가는 CPU가 계산(`PREFILL_CPU_SHARE`), 캐시 인지 라우팅을 **기본 끔**으로 두는 판단, 교체 복사 중에도 나가는 전문가는 램에서 계산 | 고정 `pcie-frac`, 주기형 대량 교체, NVMe 전문가 스트리밍, 배치 DMA(측정상 생성 이득 없음) |
| **Basalt** | 교체 수는 작게(12개가 96개보다 +15%), 창 수로 세는 결정성, 도메인 프로필 저장·로드, V4.1 FP8 KV(위치당 920B) 옵션, DSpark 드래프터는 전문가 일부(32개)만 쓰는 구성 | 피어 카드에 층 블록 통째 배치(우리는 행 샤딩), 캐시 인지 라우팅 기본 켬 |
| **DGX sPLIce** | NVMe 영구 prefix 계층, Engram을 다른 노드 램에서 RDMA로 제공하는 구조 확인 | 외부 RDMA 드래프터(지연) |
| **gr8 / 커뮤니티** | 작은 행 단위 원격 조회만 노드 사이로, 가중치는 노드를 넘지 않음 | 원격 KV 노드(우리 KV는 작음) |

## 3. 노드·프로세스·스레드

| 위치 | 구성 요소 | 코어 |
|---|---|---|
| 리더 CPU2 | **허브**: 도어벨 폴링, 부분합(AVX-512), 라우팅 id 수집·인기도 갱신, 창 스케줄러 | `isolcpus` 코어 2개(SMT 형제 끔) |
| 리더 CPU2 | **CPU 레인 작업자**: CPU2 램 풀의 콜드 전문가 청크 | 8~10코어 (FP4 표 조회 코어당 약 5GB/s) |
| 리더 CPU1 | CPU 레인 작업자(CPU1 램 풀, 2.8), 결과만 UPI로 CPU2 슬롯에 | 8~10코어 |
| 리더 | **장치별 발행 스레드**(p150a, V100, MI50×2): 영속 커널 또는 그래프 발행 | 장치당 1코어 |
| 리더 | I/O 스레드: Engram `io_uring` 읽기, prefix 캐시 쓰기 | 2코어 |
| 리더 | HTTP 서버, 토크나이저, 시장 보충 계획(창 사이) | 나머지 |
| 팔로워 소켓1·2 | 소켓별 CPU 레인 작업자, 팔로워 허브(부분합을 먼저 합쳐 리더로 1메시지) | 소켓당 작업자 + 허브 1코어 |
| 팔로워 | 장치별 발행 스레드(MI50×2, 4060Ti) | 장치당 1코어 |

- 메모리 고정: 소켓별 풀은 `mbind(MPOL_BIND)` + 노드별 1GB 페이지. 커널·OS 메모리는 CPU1 쪽으로 몰아 둔다(`movablecore`, 노드별 hugepage).
- 지터 제거: `nohz_full`, `rcu_nocbs`, `irqaffinity`, `pcie_aspm=off`, `intel_idle.max_cstate=0`. 인터럽트가 몰린 코어는 작업자에서 뺀다.

## 4. 데이터 배치

| 데이터 | 형식 | 위치 | 비고 |
|---|---|---|---|
| dense(attention·공유 전문가·LM head 등) 7.3GB | FP8 | 리더 GPU 4장 TP | 팔로워는 dense 없음 |
| 라우터 | BF16/BFP8 | 모든 GPU에 복제(층당 2MB) + p150a SRAM | 왕복 3 → 2 |
| 인덱서·top-k | | p150a SRAM | id만 호스트로 |
| KV | BF16 3.2KB/토큰 (FP8 옵션 약 0.9KB) | 리더 GPU (MQA 복제) | 200K = 0.64GB. 64토큰 CoW 페이지 |
| 핫 전문가 약 101GB (35%) | FP4 원본 | 두 노드 GPU에 대역폭 비율로 행 샤딩 | 정적 + 이동(20~30%) + 선반입 링 |
| 콜드 전문가 약 188GB | FP4 원본 (옵션: 드문 전문가만 2.25비트) | 소켓 풀에 행 단위 분할 | 청크 = 행 조각, 홈 소켓 고정 |
| Engram 196GB | 원본 | 리더 NVMe 1장(CPU1 x8, DRAM 있는 제품) + 램 행 캐시. 미래: CPU1 DCPMM App Direct | 토큰 확정 즉시 비동기 읽기 ([storage-network](storage-network.md)) |
| MTP 3층 5.6GB | FP8 | 리더 GPU | DMTP 첫 토큰 |
| DMTP 블록 드래프터 | | 리더 p150a (측정 후 확정) | 한국어를 섞어 직접 학습(HC 반영) |
| KV prefix 영구 캐시 | 압축 KV + 인덱서 키 | 램(몇 개) + NVMe 별도 파티션 | 요청 시작 때만 읽음 |

## 5. 한 스텝(검증 창) 실행 순서

창 = 확정 토큰 1 + 초안 R−1. 모든 상태 쓰기(KV, 인덱서 키, MTP 상태)는 **스크래치 슬롯**에 하고 수락된 토큰만 커밋한다(VX 불변식).

```
창 시작: 시장 임대 획득(ready 슬롯 전부) → 기기 테이블 확정 → 초안 생성(MTP 1회 + 블록 드래프터 1회)
층 l = 0..39:
  1. attention + 인덱서 (리더 GPU, KV·인덱서는 p150a/리더)            ← 리더 노드 안 배리어만
  2. 라우터(복제본)로 top-6 → id를 허브·팔로워 허브에 한 방향 기록
     · 허브: 인기도 카운트 갱신, 다음 층 예측(HC 평균 게이트) → 등급 1 선반입 판단
  3. MoE
     · GPU: 상주 전문가의 자기 행 조각 계산(게이트 가중치 곱해 하나로 합침)
     · CPU 레인: 미스 전문가의 청크를 소켓 큐에 발행 → 작업자가 클레임·계산
     · 마감(예측×2.0+50µs) 지나면 남은 청크는 같은 노드 GPU가 가져가 계산
  4. 부분합: 팔로워 허브가 먼저 합쳐 1메시지(RDMA) → 리더 허브 합산 → 리더 GPU VRAM에 밀어 넣기
  5. Engram: 0층 계산 뒤에 숨긴 비동기 읽기 결과 반영
창 끝: 수락 판정(엄격) → 커밋 → 임대 해제 → 에포크 진행
창 사이(CPU 풀이 놀 때): 등급 2 시장 보충(rent×1.25 초과, 최대 8개)
```

## 6. 전문가 캐싱·CPU 오프로딩

상세 설계는 [hot-expert-adapt](../details/expert-cache.md). 우리 구성에 맞춘 핵심만:

- **청크 = 행 조각.** 콜드 전문가는 행 단위로 소켓 풀에 나뉘어 있다(2.1). 각 소켓은 자기 행 조각만 청크로 발행하고 **소켓을 넘어 훔치지 않는다**(가중치는 QPI·UPI를 건너지 않음). GPU 폴백도 같은 노드 GPU만.
- **가치 = p_use × t_save × ρ(층) / 바이트.** 콜드 전문가는 모든 풀에 행 분할되므로 t_save는 전문가마다 같다. VRAM은 핫 전문가 순서로 채우고, 콜드 사이에 DDR4/DDR3 구분은 없다. DDR3 속도는 행 분할 비율(시작 시 실측)로 맞춘다. 비율을 틀리면 −7%, 맞추면 DDR3 1333에서도 −2% 안팎([3.7](../details/expert-cache.md#37-콜드-전문가-램-배치)).
- **두 노드 캐시는 전역 결정 하나로 움직인다.** 적중은 두 노드 GPU가 모두 자기 몫 행을 가질 때만이다. 리더 허브가 승격·강등과 에포크를 층당 메시지에 실어 보내고, 각 노드는 자기 램에서 자기 행만 복사한다([storage-network 8](storage-network.md#8-팔로워의-핫-전문가-캐싱)).
- **WaterFill은 그대로 둔다.** 지금 계산으로는 "전부 CPU"가 답이지만, 창 R이 커지거나(같은 전문가를 여러 행이 써서 착지 이득↑) 링크가 바뀌면 답이 바뀐다.
- **교체 복사는 CPU 풀이 놀 때만**(dense·동기화 구간, 전부 적중한 층). 링크 대역폭이 아니라 **DRAM 대역폭**을 가격으로 쓴다.
- **캐시 인지 라우팅은 옵트인**, 품질 관문 통과 시에만.

## 7. 동기화

[optimization-plan 3절](optimization-plan.md#3-동기화-2순위-9--6ms면-18) 그대로다. 핵심:
- 각 장치는 부분합 하나(게이트 가중치를 미리 곱해 합친 벡터)를 허브 핀드 슬롯에 쓰고 64B 카운터를 올린다. 허브는 `isolcpus` 코어에서 폴링한다.
- 허브는 결과를 GPU VRAM에 직접 밀어 넣고(대형 BAR, NT store), GPU는 자기 VRAM을 폴링한다. PCIe 읽기가 없다.
- 같은 소켓 MI50끼리는 P2P 사전합, 노드 간은 CX3 GDR(받는 쪽 VRAM), 그 밖은 호스트 슬롯.
- 배리어 참가자는 층마다 일을 받은 장치만. 목표 2~3ms/토큰.

## 8. 추측 디코딩

| 항목 | 결정 | 근거 |
|---|---|---|
| 방식 | **DMTP**: 네이티브 MTP가 첫 토큰, 블록 드래프터가 그 토큰을 문맥에 붙여(Prefix Shifting) 나머지를 병렬 예측 | Qwen DMTP 논문, VX V100 실측 한국어 DMTP 2.28배(엄격) |
| 수락 | **엄격 무손실 기본**. 느슨한 수락은 옵트인 + 손실 등급 기록 | VX는 느슨한 수락이 기본이라 그 수치는 비교에서 제외 |
| 초안 형태 | 체인 + 신뢰도 컷(VX `c0.5`류: 초안 확률 0.5 미만에서 끊기). 트리는 2단계 | VX 엄격 모드에서 `c0.5`가 `chain7`보다 빠름(286.7 vs 281.6) |
| 초안 길이 | 미스 예측과 연동: 산문 1~2, 코드 3~4에서 시작. 검증 행이 늘면 층당 고유 전문가가 늘어 미스가 는다 | [optimization-plan 7절](optimization-plan.md#7-mtp) |
| R 버킷 | 창 행 수 {2, 4, 8, 16}별로 그래프·WaterFill 표를 따로 | VX R 버킷 |
| 공짜 초안 | 토큰 재활용, N-gram 접미사 일치(구조화·반복 텍스트) | VX `token_recycling`, `prose` |
| 드래프터 학습 | V4.1용 없음 → HC 반영 직접 학습, **한국어 데이터를 처음부터** | VX·채널 이식 사례(영어 드래프터는 한국어에서 약함) |
| 드래프터 전문가 | 블록 드래프터가 MoE를 쓰면 상위 32개만 | Basalt `--draft-experts 32` |

## 9. 프리필

- **p150a가 주력**(BFP8 텐서 연산). 긴 프롬프트는 청크로 나눠 처리하고, 각 청크에서 **많은 토큰이 라우팅된 전문가는 GPU로 흘려 계산, 소수 토큰만 쓰는 전문가는 CPU 풀이 계산**한다(Strata `PREFILL_CPU_SHARE`, Basalt 기본 0.6과 같은 발상).
- 디코드와 프리필 청크를 섞어 돌린다(VX `choose_mix`: 끼워 넣기 / K창마다 / 분리 중 TTFT 가중으로 선택).
- 프리필 중 드래프터용 은닉 상태 탭을 같이 저장한다(VX S4 탭 캡처: 12K TTFT 26.3초 → 5.9초).
- V100은 FP16 텐서코어를 hi+lo 두 번 돌리는 정확 GEMM을 기본으로 한다(한 번만 돌리는 손실 옵션은 약 40% 빠름).

## 10. KV·prefix·상태

- **KV 페이지 풀:** 64토큰 단위, 참조 카운트 + Copy-on-Write. 동시 요청이 같은 prefix를 공유한다.
- **Radix prefix 캐시**(VRAM/램) → **NVMe 영구 계층**(블록 해시 체인, 압축 KV + 인덱서 키 + 마지막 윈도 128 KV). 150K 프롬프트 복원 약 0.2초 목표.
- **슬롯 상태 저장:** 멈춘·선점된 요청의 KV·MTP 상태를 디스크에.
- KV 형식: BF16 기본, FP8 옵션(Basalt V4.1 FP8 920B/위치). 200K에서 VRAM 여유가 모자랄 때만.

## 11. 서버

- OpenAI 호환: `/v1/chat/completions`, `/v1/completions`, **`/v1/responses` + `previous_response_id`**(원격 TTFT), `/v1/models`, `/health`, 취소. SSE 스트리밍, 도구 호출.
- `--lang-guard auto`: 한국어·영어 프롬프트에서 중국어 등 다른 문자 토큰을 마스크로 막는다. 엄격 모드에서도 같은 마스크를 기준 분포에 적용한다.
- 요청 본문 gzip, 로컬 루프백 기본.

## 12. 정밀도와 품질 관문

| 모드 | 내용 |
|---|---|
| `exact` | 등급 Exact 커널만(커널 단위 종단 teacher-forced KL ≤ 0.001 인증). 추측 디코딩은 엄격 수락 |
| `reproducible` | 배치·창 구성이 바뀌어도 바이트 단위 같은 출력(누산 순서 고정, 청크 순서 고정, 적응은 창 수로) |
| `default` | Exact + 승인된 Lossy. 혼합 비트·캐시 인지 라우팅 등 손실 옵션은 모델 단위 관문 통과 시에만 |

- **모델 단위 관문:** 원본 FP4 대비 KLD ≤ 0.03, top-1 ≥ 95%. 패널은 영어·한국어·코드·도구 호출.
- **손실 기록:** 켜진 손실 스위치를 요청마다 로그에 남긴다(VX `loss_provenance`).
- 커널 등록부: (연산, 형식, 행 버킷, 장치) → 커널, 등급(Exact / Lossy / 미검증). p150a BFP4는 Lossy로 등록하고 FP4 직접 커널이 나오면 교체.

## 13. 측정·계획

- **시작 시 측정**(지문과 함께 캐시, `--remeasure`로 갱신): 장치별 HBM/GDDR 대역폭, PCIe H2D/D2H, 소켓별 램 대역폭 곡선(작업자 수별), NUMA, IRQ 코어, NVMe, RDMA 왕복.
- **계획기:** 측정값으로 VRAM 예산(dense·KV·드래프터·전문가), 행 샤딩 비율, CPU 작업자 수, WaterFill 표를 만든다. 실행 중 드리프트가 보이면 다시 계획한다.
- **계측:** 층별 p50/p95, 장치별 적중률, ρ, WaterFill k 분포, GPU 폴백 청크 수, 교체 바이트와 DRAM 경쟁 시간, 선반입 정밀도, 수락 길이, 동기화 왕복.

## 14. 장치·드라이버 고정

| 장치 | 스택 | 비고 |
|---|---|---|
| V100 | **CUDA 12.8/12.9 + 독점 드라이버 R580 계열** | CUDA 13부터 sm_70 제외, nvidia-open 미지원. **HBM 클럭 언락 안 함** |
| 4060 Ti | 같은 독점 드라이버(팔로워) | |
| MI50 | ROCm (gfx906 지원 마지막 판과 최신판을 재 보고 고정) | 커널 기준선: Strata gfx906 포크 |
| p150a | tt-metal 고정 버전 | 펌웨어 업데이트 금지 구간 확인 |
| NIC | inbox mlx4 + 직접 패치 dma-buf | [cx3-gdr-port](../details/cx3-gdr-port.md) |

## 15. tuff 모듈 구성

```
tuff/
├── probe/        하드웨어 측정·캐시
├── plan/         VRAM·램 예산, 행 샤딩 비율, WaterFill 표, 재계획
├── model/v41/    V4.1 참조 디코드(압축 KV·인덱서·Engram·HC·sqrtsoftplus 라우팅·MTP), CPU FP32 기준 구현
├── kern/         장치별 커널 + 등록부(Exact/Lossy) — cuda_sm70, cuda_sm89, hip_gfx906, tt_bh, cpu_avx512
├── hub/          도어벨 슬롯, 부분합, 밀어 넣기, 노드 간 RDMA
├── offload/      시장(market), 스케줄러(sched: 등급 0/1/2), CPU 레인(청크 클레임·폴백), 창 임대·에포크, 인기도
├── spec/         MTP·DMTP·토큰 재활용·N-gram, 엄격/느슨 수락, R 버킷
├── prefill/      청크 프리필, 전문가 GPU/CPU 분담, 탭 캡처, 디코드 섞기
├── kv/           페이지 풀, radix prefix, NVMe 영구 계층, 슬롯 상태 저장
├── engram/       NVMe io_uring 읽기·버퍼
├── serve/        HTTP(OpenAI·Responses), 스케줄러, lang-guard
└── tools/        KL 패널·부트스트랩, 프로필 생성, 벤치 세트(해시 고정)
```

## 16. 구현 순서와 완료 기준

| 단계 | 내용 | 완료 기준 |
|---:|---|---|
| 1 | V4.1 참조 디코드(CPU) + 실제 가중치 | 라우팅·로짓이 공식 구현과 일치 |
| 2 | 장치별 전문가 GEMV + 등록부 | 장치별 실효 대역폭 실측, Exact 인증 |
| 3 | 허브 도어벨 동기화(1노드) | 왕복 10~15µs, 층별 p95 |
| 4 | CPU 레인(청크 클레임) + 행 분할 콜드 경로 | 미스 1개 약 0.15ms, 폴백 동작 |
| 5 | 시장·스케줄러·창 임대(정적 → 이동) | 작업 전환 후 적중률 회복 곡선 |
| 6 | 2노드(RDMA, 팔로워 허브) | 노드 간 왕복 12~15µs |
| 7 | MTP → DMTP(드래프터 학습) | 엄격 수락 길이, 한국어 수락률 |
| 8 | 프리필(p150a) + KV 페이지·prefix 캐시 + 서버 | TTFT, 재시작 후 prefix 복원 |
| 9 | 손실 옵션(콜드 저비트, FP8 KV, 캐시 인지 라우팅) | 모델 단위 관문 통과 여부 |

## 17. 하지 않는 것

- V100 HBM 클럭 언락.
- 느슨한 수락을 기본값으로.
- 캐시 인지 라우팅을 기본값으로(긴 에이전트 세션 반복 루프).
- NVMe로 전문가 밀어내기·스트리밍(미스 1회 약 6ms).
- 주기형 대량 교체(96개 라운드). 교체는 창당 최대 8개, 놀 때만.
- 피어 카드에 층 블록 통째 배치. 행 샤딩만.
- CUDA 13 이상(V100 제외됨), nvidia-open 드라이버(V100 미지원).

## 출처

- VoltaXceed: [README](https://github.com/wjsghk7664/VoltaXceed), [ARCHITECTURE](https://github.com/wjsghk7664/VoltaXceed/blob/main/docs/ARCHITECTURE.md), [BENCHMARKS](https://github.com/wjsghk7664/VoltaXceed/blob/main/docs/BENCHMARKS.md), 소스 `src/offload/`, `src/tier/`, `src/spec/`
- Strata: [HOW_IT_WORKS](https://github.com/Niko1221/Strata/blob/main/docs/HOW_IT_WORKS.md), [DETAILS](https://github.com/Niko1221/Strata/blob/main/docs/DETAILS.md), [BATCHED_DMA](https://github.com/Niko1221/Strata/blob/main/docs/BATCHED_DMA.md), [DISJOINT_EXPERT_CACHE](https://github.com/Niko1221/Strata/blob/main/docs/DISJOINT_EXPERT_CACHE.md), `engine/src/core/expert_cache.cpp`, `pcie_share_rule_test.cpp`
- Basalt: [README](https://github.com/jesdga95/basalt), [adaptive](https://github.com/jesdga95/basalt/blob/main/docs/configuration/adaptive.md), [gpus](https://github.com/jesdga95/basalt/blob/main/docs/configuration/gpus.md), [deepseek41](https://github.com/jesdga95/basalt/blob/main/docs/models/deepseek41.md), [#278](https://github.com/jesdga95/basalt/issues/278), [#153](https://github.com/jesdga95/basalt/issues/153)
- 커뮤니티 사례: [community-cases](../details/community-cases.md)
