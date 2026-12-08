# 커뮤니티 검증 사례와 엔진(tuff) 적용안

[AI 로컬 홈랩 채널(arca.live)](https://arca.live/b/aihomelab)에서 우리 구성과 겹치는 글을 2026-12-04에 읽고 정리했다.
수치는 **작성자가 보고한 값**이다. 우리가 잰 값이 아니다. 각 항목의 "우리 검증"은 하드웨어 입고 뒤 [측정 먼저](../archive/optimization-plan.md#1-측정-먼저-하드웨어-입고-직후) 단계에서 확인한다.
그림으로만 올라온 벤치 수치는 옮기지 않았다.

## 요약: 적용 순위

| 순위 | 적용 | 근거 사례 | 우리 예상 효과 | 위치 |
|---:|---|---|---|---|
| 1 | KV prefix를 NVMe에 영구 저장 | DGX sPLIce: 150K 프롬프트 복원 2.58초 (prefill이면 58.6초) | TTFT 대폭 단축 (decode 무관) | [1](#1-nvme-영구-prefix-캐시) |
| 2 | API에 Responses 방식 이어가기 | 원격 TTFT 20초 → 수백 ms | 원격 사용 시 TTFT | [2](#2-api-대화-이어가기-responses-방식) |
| 3 | 전문가별 혼합 비트 + KLD 관문 | sPLIce: 1,414개만 재인코딩, KLD 0.018 / top-1 95.9% | 콜드 2.25비트(2.8~2.9)의 품질 근거 | [3](#3-전문가별-혼합-비트와-품질-관문) |
| 4 | DMTP 드래프터 | Qwen DMTP: DFlash 대비 처리량 최대 +23.75%, V100 엔진 이식 사례 | README 최종 TPS의 DMTP 열 | [4](#4-dmtp) |
| 안 함 | V100 HBM2 클럭 언락 | 대역폭 +20%, MTP 종단 +5~7% (V100만, 34~39도에서 측정) | 하지 않음 (결정) | [5](#5-v100-hbm2-메모리-클럭-언락-하지-않음) |
| 6 | MI50 커널 비교 기준: Strata gfx906 | MI50에서 Strata 구동 확인 | 커널 기준선 | [6](#6-mi50-strata-gfx906-포크) |
| 7 | 원격 램 노드 + RDMA 구조 확인 | sPLIce(Engram을 x86 램에서 RDMA로), gr8(DDR3 KV 노드) | 우리 리더·팔로워 설계 방향 확인 | [7](#7-원격-램rdma-구조-사례) |
| 관찰 | FITQ (명령어를 줄인 트렐리스 양자화) | 오픈 스펙 + C99 레퍼런스, Ampere만 튜닝 | 콜드 저비트 형식 후보 | [8](#8-지켜볼-것) |

## 1. NVMe 영구 prefix 캐시

**사례.** [DGX sPLIce](https://arca.live/b/aihomelab/187750155)는 V4.1 Flash를 DGX Spark 2대에서 돌리며 prefix를 Spark의 NVMe 계층에 저장한다.
작성자가 보고한 결과:
- 150K 토큰 프롬프트가 prefill 58.6초 대신 NVMe에서 2.58초 만에 복원됐다.
- 엔진을 재시작한 뒤 첫 요청에서 107,821토큰 프롬프트의 95.1%를 계층에서 읽었다.
- 5,050토큰 합성 프롬프트는 캐시가 없으면 10.2초, 계층에서 복원하면 2.0초였다.

**우리에게 맞는 이유.** V4.1의 KV는 토큰당 3.2KB(BF16, 압축 KV + 인덱서 키)뿐이다.
- 크기: 150K면 약 480MB, 200K면 약 640MB다.
- 읽기 시간: NVMe 한 장에서 0.2초 안팎이다.
- 비교: prefill은 MI50·V100·p150a 조합에서 수십 초가 걸린다. 그래서 같은 시스템 프롬프트나 긴 문서를 다시 쓰는 에이전트 작업에서 효과가 가장 크다.

**tuff 적용.**
1. 키: 토큰 블록(예: 256토큰) 단위 해시 체인. 블록 경계를 V4.1 압축 비율(2)과 인덱서 블록(8)의 배수로 맞춘다.
2. 값: 층별 압축 KV + 인덱서 키 + 윈도 128 KV. 윈도 KV는 마지막 블록에만 필요하다.
3. 저장: Engram과 같은 NVMe를 쓰되 다른 파티션에 둔다. `io_uring` + `O_DIRECT`로 읽는다. 쓰기는 요청이 끝난 뒤 비동기로 한다.
4. **decode 중에는 읽지 않는다.** 복원은 요청 시작(prefill 자리)에서만 하므로 Engram 읽기(토큰당 50~90µs)와 겹치지 않는다.
5. 무효화: 모델·양자화·엔진 버전 해시를 헤더에 넣는다.

**우리 검증.** 32K·128K·200K 프롬프트로 (a) 처음 prefill 시간, (b) 재시작 뒤 복원 시간, (c) 복원 직후 decode 출력이 캐시 없을 때와 바이트 단위로 같은지를 확인한다.

## 2. API 대화 이어가기 (Responses 방식)

**사례.** [딥시크 TTFT 최적화 후기](https://arca.live/b/aihomelab/188478040): 로컬 DeepSeek를 원격 카페에서 쓰자 TTFT가 20초 가까이 됐다.
원인은 GPU가 아니라 Chat Completions가 **매 턴 대화 전체(수백 KB~수 MB)를 다시 업로드**한 데 있었다.
Responses API의 `previous_response_id`로 이전 응답을 서버에서 이어받게 해 해결했다. 해외에서 붙으면 왕복 120ms가 기본으로 깔린다는 점도 짚었다.

**tuff 적용.**
- OpenAI 호환 서버에 `/v1/responses`와 `previous_response_id`를 지원한다. 서버가 대화 상태와 1번의 KV prefix를 들고 있으므로, 업로드도 prefill도 새 내용만 한다.
- `/v1/chat/completions`도 유지하되, 들어온 messages의 prefix 해시가 캐시와 맞으면 재사용한다(1번과 같은 키).
- 요청 본문 압축(gzip)을 받는다.

**우리 검증.** 대화 20턴 이후 업로드 바이트와 TTFT를 두 방식으로 비교한다. 측정은 서버 안과 원격에서 따로 한다.

## 3. 전문가별 혼합 비트와 품질 관문

**사례.** [DGX sPLIce](https://arca.live/b/aihomelab/187750155)의 가중치는 HeNryous의 V4.1 EXL3 2.75bpw다.
- 비트 배분: 전체 크기는 같게 두고 **라우팅 전문가 15,360개 중 1,414개만** 다시 인코딩해 법률 도메인 쪽으로 비트를 몰아줬다.
- 품질: 실제 도구 호출 턴에서 KLD 0.018, 원본과 top-1 일치 95.9%였다.
- 비교: 같은 패널에서 sudoingX의 2.8bpw는 KLD 0.0175로 더 가까웠다. bertholomus의 2.52bpw는 다른 테스트 세트에서 top-1 79.4%였다.
- 측정 방법: KLD는 sudoingX의 `p4_kld.py`로 쟀다. 원본 체크포인트와 양자화 모델에 같은 토큰을 teacher forcing으로 넣는 방식이다.

**우리에게 의미.** 콜드 전문가만 2.25비트로 내리는 안([2.9](../archive/optimization-plan.md))은 **어떤 전문가를 몇 비트로 둘지 도메인 빈도로 정한다**는 점에서 이 사례와 같다.
사례가 보여주는 것은 일부 전문가만 바꿔도 전체 KLD가 작게 유지된다는 점이다.

**tuff 적용.**
1. 전문가별 비트 표(층, 전문가 → FP4 / 2.25비트)를 가중치 변환 단계에서 만든다. 섞은 프로필 빈도 하위부터 내린다.
2. 품질 관문: 원본 FP4 대비 KLD와 top-1을 영어·한국어·코드·도구 호출 패널로 잰다. **KLD 0.03 이하, top-1 95% 이상**이 아니면 해당 비율을 쓰지 않는다.
3. 캐시 인지 라우팅([2.10](../archive/optimization-plan.md))도 같은 관문을 통과해야 켠다.

**주의.** 같은 V4.1의 Basalt UD-IQ2_XXS로는 결과물이 망가진 사례가 있다([글](https://arca.live/b/aihomelab/189857445)). 전체를 2비트로 내리면 안 된다.

## 4. DMTP

**사례.** [Qwen DMTP 공개](https://arca.live/b/aihomelab/190867313): 네이티브 MTP가 첫 토큰을 내고, DFlash2 블록이 그 토큰을 문맥에 붙여(Prefix Shifting) 둘째 토큰부터 병렬로 예측한다.
- 공개물: 논문(2026-11-27), Qwen3.6-27B·Qwen3.8 Flash Next용 드래프터, SGLang 코드.
- 성능: DFlash 대비 실제 서빙 처리량이 최대 +23.75%다.
- 이식 사례: 채널 사용자가 **V100 전용 엔진 VoltaXceed**에 DMTP를 붙였다([후기](https://arca.live/b/aihomelab/190923969), [한국어 증류판](https://arca.live/b/aihomelab/190940392)). 처음엔 DFlash보다 약간 밀렸지만 개선 여지가 크다고 했다. 영어 드래프터라서 **한국어 보강 증류**를 따로 하고 있다.

**DSpark 수락률 실측 (sPLIce, 초안 5개 중 수락).**

| 출력 | 수락 |
|---|---|
| 산문 | 2.1~2.3 |
| 코드 | 4.2~4.5 |
| 구조화 출력 | 4.96 |

우리 모델(mtp.py의 P0)은 코드 초안 4개에서 약 3.8토큰/스텝이다. 실측보다 보수적이다.

**V100 실측 (VoltaXceed, 4× V100 NVLink, 기본 클럭, 엄격 무손실).** Qwen3.8-Flash-Next 기준 MTP 없음 108.1 t/s → 네이티브 MTP 235.8(2.18배, 토큰/스텝 3.95), 한국어 DMTP 246.6(2.28배, 3.78), DFlash2 243.7(2.25배, 4.00).
이 엔진은 기본값이 손실 있는 느슨한 수락(`--relax 0.30`)이라 그 값이 더 높다. 우리는 엄격 수치만 비교에 쓴다.

**tuff 적용.**
- [7절](../archive/optimization-plan.md#7-mtp) 계획을 그대로 간다. V4.1용 드래프터는 없으므로 HC를 반영해 직접 학습한다.
- **한국어 데이터를 처음부터 섞는다.** 영어 드래프터로는 한국어 수락률이 떨어진다는 것이 위 이식 사례의 교훈이다.
- VoltaXceed가 공개되면 V100(sm_70) 커널을 참고한다.

## 5. V100 HBM2 메모리 클럭 언락 (하지 않음)

**결정: V100은 언락하지 않는다.** 기본 클럭(877.5MHz)으로만 쓰고, 계획·속도 계산에도 넣지 않는다.

**참고로 본 사례.** [FBR RAM Downloader](https://arca.live/b/aihomelab/190639104)는 PCI BAR0로 HBM PLL을 직접 써서 877.5MHz를 1,053MHz(+20%)로 올린다.
- [VoltaXceed 벤치](https://github.com/wjsghk7664/VoltaXceed/blob/main/docs/BENCHMARKS.md): MTP 켠 종단 +5.3~6.7%, 엄격 무손실 +8~12%. 단 측정 조건이 34~39도, ECC 에러 0이다.
- 채널 실사용자는 언락 뒤 70도 초반에서 카드가 떨어져 나가고 더블비트 ECC 에러로 불량 페이지가 생겼다([주의](https://arca.live/b/aihomelab/191139806)).

**하지 않는 이유.**
- 우리 V100은 SXM2 + 어댑터 + 블로워라 위 사고 사례와 같은 위험군이다.
- V100은 핫 전문가 일부만 맡아 전체 이득이 +1~2%뿐이다. 카드를 잃거나 조용한 데이터 손상을 겪을 위험과 맞바꿀 값이 아니다.

## 6. MI50: Strata gfx906 포크

**사례.**
- [mi50도 스트라타 잘 됨](https://arca.live/b/aihomelab/185149365): Strata v0.1.39부터 MI50/MI60/Radeon VII를 지원한다. 릴리스 바이너리에는 없어서 직접 빌드해야 한다(`docs/OLDER_GPUS.md`).
- [B70 vs MI50](https://arca.live/b/aihomelab/188475990): gfx906 포크(`janus-reith/strata-gfx906`)로 Qwen3.8-Flash-Next Q4_K_XL을 돌렸다. 조건은 EPYC 7F72와 DDR4-3200 8채널, 컨텍스트 131K, INT8 KV, MTP 3이었다. 최근 몇 달 사이 ROCm 개선으로 성능이 많이 올랐다는 언급이 있다.

**tuff 적용.**
- HIP 백엔드([11절](../archive/optimization-plan.md#11-엔진tuff에-필요한-것) 2번)를 만들 때 이 포크의 gfx906 전문가 GEMV를 **기준선**으로 삼는다. 같은 카드, 같은 전문가 크기에서 tuff 커널이 이보다 느리면 커널부터 고친다.
- ROCm 버전을 고정하기 전에 최신판과 마지막 gfx906 공식 지원판을 둘 다 잰다.

## 7. 원격 램·RDMA 구조 사례

| 사례 | 구성 | 결과 (작성자 보고) | 우리와의 관계 |
|---|---|---|---|
| [DGX sPLIce](https://arca.live/b/aihomelab/187750155) | Spark 2대 TP2 + x86 박스(**Engram 테이블을 램에 두고 RDMA로 제공**, 3090 2장에서 DSpark 드래프터) | 코드 1스트림 110 t/s, 산문 66, prefill 4K~256K 2,606~2,827 t/s, KV 풀 약 193만 토큰 | Engram·초안을 다른 상자로 빼는 방향이 같다. 작성자는 "외부 RDMA는 지연 때문에 기대보다 느리다"고 했다 |
| [gr8 원격 KV](https://arca.live/b/aihomelab/189180249) | X79 + DDR3 128GB + ConnectX-5로 KV 노드 (약 1,000달러) | GLM-5.3 KV 40GB를 원격에 둠. decode 저하 없음, 장문 prefill −10%. RDMA 작은 행 읽기 P50 3.8µs (로컬 NVMe 43µs) | 팔로워(X99 + DDR3)와 같은 등급의 장비가 실전에서 쓰인다. 댓글: 가중치를 원격 RDMA로 읽으면 느려서 못 쓴다 |
| [4× Spark 원본 MXFP4](https://arca.live/b/aihomelab/190851600) | V4.1 원본 가중치, 4노드 | 손실 옵션 켜면 산문 170 / 에이전트 230, 끄면 산문 90 / 코드 147 | 손실 옵션이 무엇을 깎는지 레포 확인 필요. 무손실 값만 비교 대상으로 쓴다 |

**우리 설계에 주는 확인.**
- 원격 노드는 **작은 행 단위 조회(Engram 행, KV 블록)** 에 적합하다. 우리 노드 간 트래픽도 층당 활성값·부분합·라우팅 id뿐이라 이 범주다. 링크 사용률 4.6%로 계산된 것과 맞는다.
- 전문가 가중치 자체를 노드 사이로 옮기는 설계는 피한다. 핫 전문가 승격도 노드 안에서만 한다([hot-expert-adapt](expert-cache.md) 4번).
- 지연이 핵심이라 GDR([cx3-gdr-port](cx3-gdr-port.md))과 도어벨 동기화가 그대로 1순위다.

## 8. 지켜볼 것

- **FITQ** ([글](https://arca.live/b/aihomelab/191030001)): 트렐리스 양자화(QTIP/EXL3 계열)의 디코딩 명령어 수를 줄인 오픈 포맷이다. C99/Python 레퍼런스와 적합성 벡터가 공개됐다.
  - 현황: 튜닝은 Ampere(sm_80/86)만 됐다. MI50(HIP)·CPU 커널은 직접 이식해야 한다.
  - 기존 트렐리스의 문제: Intel B70에서 EXL3 디코딩이 ALU 병목으로 4비트 경로의 절반(116 vs 236 t/s)이었다.
  - 우리 판단: 콜드 2.25비트 전문가를 CPU에서 풀 때 ALU가 병목이 될 수 있다. 2.9 구현 때 FITQ와 단순 2비트 블록 형식을 같이 재 본다.
- **VoltaXceed** ([깃허브](https://github.com/wjsghk7664/VoltaXceed), 2026-12-05 공개): V100 전용 Qwen MoE 엔진. **전문가 캐싱·CPU 오프로딩 방식을 tuff에 채택했다** → [hot-expert-adapt](expert-cache.md).
  그 밖에 참고: CUDA 12.8/12.9 + R590 미만 드라이버(CUDA 13부터 sm_70 제외), `--lang-guard`(한국어·영어 프롬프트에서 다른 문자 토큰 차단), 커널 등록부의 Exact/Lossy 등급(엄격 모드는 종단 KL 0.001 이하 인증 커널만), V100 prefill FP16 hi+lo 정확 GEMM.
- **Step 5 사용 후기** ([글](https://arca.live/b/aihomelab/190793668)): 가끔 무한루프에 빠지고 태스크 완수가 느리다는 평이다. [step5.md](step5.md)의 "추후 구동 예정" 판단을 유지한다.

## 해당 없음 (읽었지만 적용하지 않음)

- **BasinKV** ([글](https://arca.live/b/aihomelab/190988311)): KV를 RAM/NVMe에 두고 일부 블록만 GPU로 가져오는 방식이다. V4.1은 자체 인덱서(top-512)와 압축 KV로 200K에도 KV가 0.64GB라 필요 없다.
- **실시간 KV 크기 조절** ([글](https://arca.live/b/aihomelab/191135300)): 동시 요청 수를 바꿀 때 유용하지만, 우리는 1~4스트림이고 KV가 작아서 우선순위가 낮다.
- 채널에 HR630X, Tenstorrent/p150a, InfiniBand 글은 없었다.
