# 추후 구동 예정: StepFun Step 5

> **상태 (2026-12-03):** Step 5 정식판은 2026-12-01 API 전용으로 나왔다. 가중치는 "나중에 공개" 예정이다.
> 아래 수치는 공개된 **Step-5-Preview**의 `config.json`과 `model.safetensors.index.json`에서 계산했다. 정식판 구조가 같다고 가정한다.

## 구조 (Preview config 기준)

| 항목 | 값 |
|---|---|
| 전체 / 토큰당 활성 | 약 601G (+ 비전 인코더) / 약 27G |
| 층 | 92 (0~2층과 91층은 dense MLP, 3~90층 88개가 MoE) + MTP 3층 (`num_nextn_predict_layers = 3`) |
| 전문가 | 층당 routed 352개 중 8개 + 공유 1개, 크기 3 × 4096 × 1536 = **18.87M** (DeepSeek V4.1의 약 절반) |
| 라우터 | `use_moe_router_bias = True` (선택 전용 bias, 캐시 인지 라우팅 훅으로 쓸 수 있음), `norm_expert_weight`, 스케일 3.0 |
| attention | GQA 64헤드 / KV 4그룹, head_dim 192, 헤드별 게이트. 4층 중 3층은 슬라이딩 윈도 512, 4층마다 1층(23층)은 full + 희소 인덱서(top-512, CSA 블록 압축) |
| 컨텍스트 | 1M 토큰 |
| 공개 체크포인트 | FP8(게이트), BF16 1,208.7GB, NVFP4 394.2GB (전문가 NVFP4, attention·공유 전문가·라우터는 BF16 유지) |

## 크기

| 구성 요소 | 파라미터 | 저장 형식 | 크기 |
|---|---:|---|---:|
| routed 전문가 30,976개 | 584.7G | NVFP4 (e2m1 + 16개마다 e4m3 스케일, 4.5비트) | **329GB** (개당 10.6MB) |
| 비전문가 (attention 9.86G, 공유 전문가, dense MLP, 라우터, 인덱서, LM head) | 약 13.3G (임베딩 제외) | FP8 | 13.3GB, **토큰당 전부 읽음** |
| MTP 3층 (층마다 dense MLP + 자체 출력 헤드) | 2.5G | FP8 | 2.5GB |
| KV (full 23층만 길이에 비례, 슬라이딩 69층은 512토큰 고정) | | BF16 | 토큰당 70.7KB → 32k 2.3GB, 128k 9.3GB (FP8 KV면 절반) |
| 토큰당 읽는 양 | | | 전문가 704개 × 10.6MB = 7.5GB + 비전문가 13.3GB |

DeepSeek V4.1과 비교하면 **전문가는 작고 많으며(704회/토큰 vs 240회), 토큰당 dense 읽기가 1.8배(13.3 vs 7.3GB), 층이 2.3배(92 vs 40)**다.
층마다 동기화가 있으므로 동기화 비용도 2.3배가 된다. 이 세 가지가 V4.1보다 느린 이유다.

## 홈랩에 올라가나

| | VRAM 128GB | 램 | 합계 |
|---|---:|---:|---:|
| 필요 | dense 13.3 + MTP 2.5 + KV·작업 7 + 전문가 105 | 전문가 224GB | |
| 지금 (램 176GB 사용 가능) | 전문가 32.0% (약 9,900개) | **48GB 부족** | 안 올라감 |
| + CPU2 DDR4 16GB×2 (208GB) | | 16GB 부족 | 안 올라감 |
| **+ HR630X CPU1 DDR4 64GB 이상** | | 충분 | **올라감** |

- **HR630X CPU1에 램을 채우는 게 사실상 필수다.** 콜드 풀 대역폭도 함께 늘어난다([최적화 계획](../archive/optimization-plan.md) 2.8).
- 대안: 가장 드문 전문가를 2.25~3비트로. 48GB를 줄이려면 하위 약 30~40%를 저비트로 둬야 해서 품질 위험이 크다.
- Engram이 없으므로 NVMe는 쓰지 않는다.

## 예상 속도 (MTP 없음 / MTP 3층, 영어 / 한국어 / 코드, t/s)

계산: [scripts/redteam/step5.py](../../scripts/redteam/step5.py). 적중률 곡선은 DeepSeek V4.1 실측을 VRAM 비율로 빌려 썼고, MTP 수락률도 DSpark 실측을 빌렸다.

| 시나리오 | 가정 | MTP 없음 | MTP 3층 (초안 수) |
|---|---|---|---|
| 낮음 | CPU1 4채널만 추가, 동기화 층당 225µs (92층 20.7ms), 수락률 80% | 26 / 29 / 24 | 33 / 41 / 46 (2/3/3) |
| 최상 | CPU2 DDR4 + CPU1 6채널, 동기화 층당 138µs (12.7ms) | 35 / 38 / 32 | 47 / 58 / 69 (2/3/3) |
| 극한 | + 콜드 2.25비트, 미스 −65% (적응 보정 + 캐시 인지 라우팅), 동기화 층당 63µs (5.8ms) | 60 / 63 / 58 | 84 / 94 / 140 (2/3/3) |

- **같은 하드웨어에서 V4.1의 약 절반 속도다.** 차이의 대부분은 층 수(동기화)와 토큰당 dense 읽기에서 나온다.
- **동기화 최적화의 가치가 V4.1보다 크다.** 층이 92개라서 층당 1µs를 줄이면 V4.1의 2.3배 효과가 난다. 동기화 가속([3.12~3.16](../archive/optimization-plan.md))이 Step 5에서는 1순위다.
- dense 6.75ms가 MTP 없는 천장을 약 100 t/s 아래로 묶는다. attention 가중치(9.86G)가 커서 dense를 BFP4 등으로 줄이는 것도 검토 대상이다.

## 엔진(tuff)에 필요한 것

1. Step 5 디코드 경로: GQA + 헤드별 게이트, 슬라이딩 윈도 512, full 층의 희소 인덱서(`ssmax`, CSA 블록 압축 top-512), 층별 부분 RoPE(full 층 1/3), SwiGLU 클램프 7.0
2. 라우터: 시그모이드/정규화 가중치 + 선택 전용 `router_bias` + 스케일 3.0
3. NVFP4 전문가 커널: e2m1 + e4m3 스케일 16개 그룹 (MI50·V100·CPU·p150a). 현재 V4.1용 FP4(32개마다 e8m0)와 스케일 형식만 다르다
4. MTP 3층 (층마다 자체 출력 헤드)
5. 비전 인코더는 텍스트 전용이면 생략

## 출처

- 모델 카드·config: [Step-5-Preview](https://huggingface.co/stepfun-ai/Step-5-Preview), [BF16](https://huggingface.co/stepfun-ai/Step-5-Preview-BF16), [NVFP4](https://huggingface.co/stepfun-ai/Step-5-Preview-NVFP4)
- 정식판 발표(API 전용, 가중치 추후): [newsforagent 2026-12-01](https://newsforagent.com/news/2026-12-01/stepfun-launches-step-5-model), [ai-tldr](https://ai-tldr.dev/releases/stepfun-step-5/)
- Preview 공개: [StepFun X](https://x.com/StepFun_ai/status/2110717330657616092), [NVIDIA AI X](https://x.com/NVIDIAAI/status/2110730497907216588)
