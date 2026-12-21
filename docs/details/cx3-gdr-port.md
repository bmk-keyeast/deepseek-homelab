# CX3 Pro GPU RDMA 포팅 계획 (dma-buf)

> **지금은 쓰지 않는다 (2026-12-21).** 팔로워 GPU가 4060 Ti와 2070S(둘 다 GeForce)라 GPUDirect RDMA 대상이 없다. 노드 간은 호스트 램 RDMA로 한다. 아래는 팔로워 소켓1에 MI50을 꽂을 때의 설계다.

HP 544+FLR-QSFP(ConnectX-3 Pro, `mlx4`)로 최신 커널에서 GPU 메모리에 직접 RDMA를 하기 위한 계획.
구버전 방식(MLNX_OFED 4.9 peer-memory + amdp2p / `nvidia-peermem`)은 쓰지 않고,
**업스트림 dma-buf 경로에 mlx4를 끼워 넣는다.** 기대 이득은 0~2%라 [최적화 계획](../archive/optimization-plan.md) 3.1(호스트 핀드 슬롯)이 먼저 돌아간 뒤에 한다.

> 아래 소스 위치는 2026-12 기준 `torvalds/linux` master, `linux-rdma/rdma-core` master, `ROCm/ROCR-Runtime` 태그를 직접 읽고 적었다.
> 시그니처는 커널 버전마다 조금씩 다르니 쓰는 커널 트리에 맞춘다.

## 1. 왜 구버전 경로가 아닌가

| | 구버전 (peer-memory) | 신버전 (dma-buf) |
|---|---|---|
| NIC 드라이버 | MLNX_OFED 4.9 LTS (CX3 지원 마지막) | 커널 inbox `mlx4_ib` + 패치 |
| 커널 | 5.4 이하 현실적 (5.6 이상 DKMS 빌드 실패 보고) | 최신 (tt-metal·tuff와 같은 커널) |
| AMD | 구 ROCm `amdp2p` | ROCm 5.6+ `hsa_amd_portable_export_dmabuf` (MI50 지원 ROCm에 있음) |
| NVIDIA | `nvidia-peermem` (V100 가능) | 오픈 커널 모듈 dma-buf (4060 Ti만, V100 불가) |
| 판단 | 두 노드가 20.04 시절 스택에 묶임 | **채택** |

## 2. 경로 전체

```
GPU(MI50) VRAM ──hsa_amd_portable_export_dmabuf──▶ dma-buf fd (+ offset)
                                                   │
rdma-core: ibv_reg_dmabuf_mr(pd, offset, len, iova, fd, access)
   └─ mlx4 provider .reg_dmabuf_mr  ← [패치 B] 없으면 EOPNOTSUPP
        └─ ibv_cmd_reg_dmabuf_mr → UVERBS_METHOD_REG_DMABUF_MR
kernel: ib_dev->ops.reg_user_mr_dmabuf  ← [패치 A] mlx4에 없음
   └─ ib_umem_dmabuf_get_pinned()  (allow_peer2peer=true, dma_buf_pin)
        └─ amdgpu_dma_buf_attach: pci_p2pdma_distance() 통과해야 peer2peer 유지
        └─ amdgpu_dma_buf_pin: 모든 attachment가 P2P면 VRAM에 고정, 아니면 GTT로 조용히 후퇴
   └─ rdma_umem_for_each_dma_block → mlx4_write_mtt  (기존 코드 그대로)
```

## 3. 확인된 사실

- **mlx4 MR 등록은 이미 일반화돼 있다.** `mlx4_ib_umem_write_mtt()`는 `rdma_umem_for_each_dma_block()`으로 umem의 DMA 블록을 MTT에 쓰고,
  페이지 크기는 `ib_umem_find_best_pgsz(umem, MLX4_PAGE_SIZE_SUPPORTED /* 4K~2G */, ...)`로 고른다.
  dma-buf umem도 같은 `struct ib_umem`이라 **MTT 쓰기·페이지 크기 계산·MR 활성화는 재사용**한다. 바뀌는 건 umem을 얻는 한 줄.
- **고정(pinned) dma-buf umem 헬퍼가 있다.** `ib_umem_dmabuf_get_pinned()` (`include/rdma/ib_umem.h`).
  attach ops에 `allow_peer2peer = true`, 내부에서 `dma_buf_pin()` + `ib_umem_dmabuf_map_pages()`. mlx5·erdma가 쓴다.
  revoke를 지원하는 `..._pinned_revocable_and_lock()`도 들어왔지만 amdgpu는 고정을 허용하므로 홈랩에선 단순 pinned로 충분.
- **해제는 공통 코드가 처리한다.** `ib_umem_release()`가 `umem->is_dmabuf`면 `ib_umem_dmabuf_release()`로 보낸다.
- **uverbs 쪽은 드라이버 op만 있으면 열린다.** `uverbs_std_types_mr.c`가 `ops.reg_user_mr_dmabuf` 유무로 메서드를 노출한다.
- **rdma-core mlx4 프로바이더에는 `.reg_dmabuf_mr`이 없다.** mlx5의 `mlx5_reg_dmabuf_mr()`은 `ibv_cmd_reg_dmabuf_mr()`을 부르는 20줄짜리 함수다.
- **P2P 허용 목록에 우리 CPU가 이미 있다.** `drivers/pci/p2pdma.c`의 `pci_p2pdma_whitelist[]`:
  Xeon E5 v3 `0x2f00/0x2f01`, E5 v4 `0x6f00` (둘 다 `REQ_SAME_HOST_BRIDGE`), Skylake-E/Cascade Lake `0x2020`, `0x2030~0x2033`.
  → **커널 패치 불필요.** 단 X99-T8D는 같은 호스트 브리지(같은 소켓)끼리만 허용.
- **amdgpu는 P2P 실패 시 조용히 GTT(호스트 메모리)로 후퇴한다.** 등록은 성공하고 데이터도 맞지만 P2P가 아니다. 반드시 실측으로 확인.
  VRAM 고정 시 `AMDGPU_GEM_CREATE_CPU_ACCESS_REQUIRED`가 붙으므로 **CPU에서 보이는 VRAM(대형 BAR)**이 필요 — MI50은 기본으로 충족.
- **ROCm:** `hsa_amd_portable_export_dmabuf`는 ROCR `rocm-5.6.0`부터 헤더에 있다(5.4·5.5에는 없음). gfx906 정식 지원 마지막인 5.7과 6.x에 모두 있다.
  커널 쪽은 KFD `AMDKFD_IOC_EXPORT_DMABUF`(최신 커널 inbox에 있음). 반환되는 **offset을 반드시 MR offset에 넘긴다**(RCCL이 이걸 빠뜨린 버그가 있었다).
- **NVIDIA:** 4060 Ti는 오픈 커널 모듈 + `cuMemGetHandleForAddressRange(..., CU_MEM_RANGE_HANDLE_TYPE_DMA_BUF_FD)`.
  GeForce에서 되는지는 `CU_DEVICE_ATTRIBUTE_DMA_BUF_SUPPORTED`로 먼저 확인. V100은 오픈 모듈 미지원이라 이 경로 밖.

## 4. 패치 A: 커널 `mlx4_ib` (약 80~120줄)

`drivers/infiniband/hw/mlx4/mr.c`:

```c
struct ib_mr *mlx4_ib_reg_user_mr_dmabuf(struct ib_pd *pd, u64 offset,
					 u64 length, u64 virt_addr, int fd,
					 int access_flags, struct ib_dmah *dmah,
					 struct uverbs_attr_bundle *attrs)
{
	struct mlx4_ib_dev *dev = to_mdev(pd->device);
	struct ib_umem_dmabuf *umem_dmabuf;
	struct mlx4_ib_mr *mr;
	int shift, n, err;

	if (dmah)
		return ERR_PTR(-EOPNOTSUPP);

	mr = kzalloc(sizeof(*mr), GFP_KERNEL);
	if (!mr)
		return ERR_PTR(-ENOMEM);

	/* CX3는 ODP가 없으므로 고정(pinned) import만 */
	umem_dmabuf = ib_umem_dmabuf_get_pinned(pd->device, offset, length,
						fd, access_flags);
	if (IS_ERR(umem_dmabuf)) {
		err = PTR_ERR(umem_dmabuf);
		goto err_free;
	}
	mr->umem = &umem_dmabuf->umem;

	/* 이하 mlx4_ib_reg_user_mr()와 동일, 정렬 기준만 iova(virt_addr) */
	shift = mlx4_ib_umem_calc_optimal_mtt_size(mr->umem, virt_addr, &n);
	if (shift < 0) { err = shift; goto err_umem; }

	err = mlx4_mr_alloc(dev->dev, to_mpd(pd)->pdn, virt_addr, length,
			    convert_access(access_flags), n, shift, &mr->mmr);
	if (err) goto err_umem;

	err = mlx4_ib_umem_write_mtt(dev, &mr->mmr.mtt, mr->umem);
	if (err) goto err_mr;

	err = mlx4_mr_enable(dev->dev, &mr->mmr);
	if (err) goto err_mr;

	mr->access_flags = access_flags;
	mr->ibmr.rkey = mr->ibmr.lkey = mr->mmr.key;
	mr->ibmr.page_size = 1U << shift;
	return &mr->ibmr;

err_mr:
	(void)mlx4_mr_free(dev->dev, &mr->mmr);
err_umem:
	ib_umem_release(mr->umem);	/* is_dmabuf → ib_umem_dmabuf_release */
err_free:
	kfree(mr);
	return ERR_PTR(err);
}
```

나머지:
- `mlx4_ib_rereg_user_mr()` 맨 앞: `if (mmr->umem && mmr->umem->is_dmabuf) return ERR_PTR(-EOPNOTSUPP);` (mlx5와 같은 처리)
- `mlx4_ib.h`에 선언, `main.c`의 `ib_device_ops`에 `.reg_user_mr_dmabuf = mlx4_ib_reg_user_mr_dmabuf,`
- 빌드: 배포판 커널 소스에서 `make M=drivers/infiniband/hw/mlx4 modules` → `mlx4_ib.ko`만 교체 (DKMS로 감싸면 커널 업데이트에도 유지)
- 커널 버전에 따라 op 시그니처가 다르다(최신은 `struct ib_dmah *dmah` 인자 포함, 6.x 초중반은 없음). 쓰는 트리의 `include/rdma/ib_verbs.h`에 맞춘다.

## 5. 패치 B: rdma-core mlx4 프로바이더 (약 20줄)

`providers/mlx4/verbs.c`:

```c
struct ibv_mr *mlx4_reg_dmabuf_mr(struct ibv_pd *pd, uint64_t offset,
				  size_t length, uint64_t iova, int fd, int access)
{
	struct verbs_mr *vmr = calloc(1, sizeof(*vmr));

	if (!vmr)
		return NULL;
	if (ibv_cmd_reg_dmabuf_mr(pd, offset, length, iova, fd, access, vmr, NULL)) {
		free(vmr);
		return NULL;
	}
	return &vmr->ibv_mr;
}
```

`mlx4.h`에 선언, `mlx4.c`의 `verbs_context_ops`에 `.reg_dmabuf_mr = mlx4_reg_dmabuf_mr,`. `libibverbs`는 그대로.

## 6. 사용 쪽 (tuff)

```c
// MI50: 받는 쪽 버퍼를 VRAM에 잡고 내보냄
void *buf; hipMalloc(&buf, SZ);                       // 일반 device 메모리
int fd; uint64_t off;
hsa_amd_portable_export_dmabuf(buf, SZ, &fd, &off);
struct ibv_mr *mr = ibv_reg_dmabuf_mr(pd, off, SZ, (uintptr_t)buf, fd,
        IBV_ACCESS_LOCAL_WRITE | IBV_ACCESS_REMOTE_WRITE);
close(fd);                                            // MR이 참조를 잡고 있음
// 원격 노드는 rkey + (uintptr_t)buf로 RDMA WRITE
```

- **MI50 ↔ MI50 노드 간 GDR은 양방향 모두 가능하다.** 양쪽 MI50이 각자 CX3와 같은 소켓이면(리더 #1·#2, 팔로워 #4) 보내는 쪽 VRAM과 받는 쪽 VRAM을 둘 다 MR로 등록할 수 있다.
- **시작은 받는 쪽만 GPU, 보내는 쪽은 호스트 핀드 버퍼.** Intel Xeon(특히 Haswell/Broadwell-EP)은 장치가 다른 장치의 BAR를 **읽는** P2P가 느리다는 보고가 많다.
  송신 VRAM 직접 등록은 7-5에서 `ib_read_bw`·송신 쪽 GPU 버퍼로 재 보고, 빠르면 그때 켠다(리더 Cascade Lake 쪽이 상대적으로 유리할 수 있음).
  RDMA WRITE에서 송신 NIC는 로컬 메모리를 읽고 수신 NIC는 원격 메모리에 쓰므로, 수신 VRAM 쓰기(P2P write)만 쓰는 구성이 안전하다.
  어차피 송신 데이터(부분합)는 [3.1](../archive/optimization-plan.md)의 호스트 핀드 슬롯에 이미 모여 있다.
- **GPU가 플래그를 폴링할 때:** NIC가 쓴 VRAM은 GPU L2를 거치지 않는다. 시스템 범위 acquire 로드
  (`__hip_atomic_load(p, __ATOMIC_ACQUIRE, __HIP_MEMORY_SCOPE_SYSTEM)`)로 읽고, 데이터를 먼저 쓰고 플래그를 마지막에 쓰는
  RDMA WRITE 순서(같은 QP 안에서 순서 보장)를 지킨다. 실제로 오래된 L2 줄이 보이는지는 실측.
- 팔로워에서 대상은 **소켓1의 MI50 #4**(CX3와 같은 소켓). 리더는 CPU2 아래 MI50 #1·#2·V100 중 MI50만.

## 7. 검증 순서

1. **환경:** BIOS Above 4G Decoding 켬, `iommu=pt`(또는 끔), `lspci -vv`로 MI50 BAR0 = VRAM 크기 확인, `lspci -tv`로 CX3와 같은 루트 컴플렉스인지 확인.
2. **패치 전 탐지:** `ibv_reg_dmabuf_mr(pd, 0, 4096, 0, -1, 0)` → `EOPNOTSUPP`이면 미지원(정상), 패치 후 `EBADF`면 경로 열림(UCX 방식).
3. **등록 경로:** 커널 `dynamic_debug`로 `amdgpu_dma_buf_attach`의 `peer2peer`가 true로 남는지, `pci_p2pdma_distance()`가 음수가 아닌지 확인.
   `amdgpu_dma_buf_pin`이 VRAM에 고정했는지(GTT 후퇴 아님) — `/sys/kernel/debug/dri/*/amdgpu_vram_mm`·`amdgpu_gtt_mm` 사용량 변화로 본다.
4. **정확성:** 원격에서 패턴을 RDMA WRITE → GPU 커널이 읽어 비교. 반대로 GPU가 쓴 패턴을 원격 RDMA READ(느려도 정확한지만).
5. **성능:** perftest `ib_write_bw` / `ib_write_lat`를 호스트 버퍼 기준과 비교. perftest README에는 CUDA dma-buf 플래그
   (`--use_cuda=0 --use_cuda_dmabuf`)만 적혀 있으니, MI50은 6절 코드로 작은 핑퐁 테스트를 직접 만든다.
   목표: 층당 수십 KB에서 호스트 버퍼 경로 대비 지연 감소가 보이는지. 안 보이면 3.1 그대로 둔다.
6. **안정성:** 등록·해제 반복, 프로세스 비정상 종료 후 VRAM 누수 없음, 장시간 decode.

## 8. 위험과 대안

| 위험 | 영향 | 대응 |
|---|---|---|
| amdgpu가 GTT로 후퇴 | 동작은 하지만 P2P 아님 | 7-3으로 확인, 원인은 대개 `pci_p2pdma_distance` 실패(소켓 다름·IOMMU 설정) |
| Haswell/Broadwell P2P 쓰기도 느림 | 이득 0 | 7-5 결과로 판단, 3.1 유지 |
| gfx906용 ROCm(5.7~6.x)과 최신 커널 KFD 조합 문제 | 내보내기 실패 | ROCm 6.x 쪽부터 시도, 커뮤니티 gfx906 빌드 참고 |
| MI50 vBIOS가 바뀌어 BAR 256MB | VRAM 고정 불가 | 원래 MI50 vBIOS로 |
| 4060 Ti GeForce dma-buf 미지원 | NVIDIA 쪽 불가 | 팔로워 GDR 대상은 MI50 #4만으로 충분 |
| 업스트림 수용 | mlx4는 유지보수 모드 | 홈랩 전용 out-of-tree 모듈로 유지 |

## 9. 기대 이득

노드 간 교환은 층당 수십 KB의 부분합 하나. GDR이 없애는 것은 받는 쪽의 "NIC → 호스트 → GPU" 한 단계(층당 수 µs).
40층이면 토큰당 0.1~0.3ms, 16~28ms 대비 **약 1%(0~2%)**. 팔로워 GPU 부분합은 CPU 콜드 전문가 출력과 호스트에서 합치므로
GPU로 바로 받는 의미가 있는 건 다음 층 입력(hidden state)을 MI50 #4가 바로 쓰는 경우다.

## 출처

- 커널: [mlx4/mr.c](https://github.com/torvalds/linux/blob/master/drivers/infiniband/hw/mlx4/mr.c),
  [mlx4_ib.h](https://github.com/torvalds/linux/blob/master/drivers/infiniband/hw/mlx4/mlx4_ib.h),
  [ib_umem.h](https://github.com/torvalds/linux/blob/master/include/rdma/ib_umem.h),
  [umem_dmabuf.c](https://github.com/torvalds/linux/blob/master/drivers/infiniband/core/umem_dmabuf.c),
  [mlx5/mr.c](https://github.com/torvalds/linux/blob/master/drivers/infiniband/hw/mlx5/mr.c),
  [p2pdma.c](https://github.com/torvalds/linux/blob/master/drivers/pci/p2pdma.c),
  [amdgpu_dma_buf.c](https://github.com/torvalds/linux/blob/master/drivers/gpu/drm/amd/amdgpu/amdgpu_dma_buf.c),
  [kfd_ioctl.h](https://github.com/torvalds/linux/blob/master/include/uapi/linux/kfd_ioctl.h)
- rdma-core: [mlx4/verbs.c](https://github.com/linux-rdma/rdma-core/blob/master/providers/mlx4/verbs.c),
  [mlx5/verbs.c](https://github.com/linux-rdma/rdma-core/blob/master/providers/mlx5/verbs.c),
  [cmd_mr.c](https://github.com/linux-rdma/rdma-core/blob/master/libibverbs/cmd_mr.c),
  [perftest README](https://github.com/linux-rdma/perftest/blob/master/README)
- ROCm: [ROCR hsa_ext_amd.h (rocm-5.6.0)](https://github.com/ROCm/ROCR-Runtime/blob/rocm-5.6.0/src/inc/hsa_ext_amd.h),
  [ROCm 5.6 릴리스 노트 (gfx906 유지보수 전환)](https://rocm.docs.amd.com/en/docs-5.6.0/release.html),
  [UCX ROCm dma-buf 기본화](https://github.com/openucx/ucx/pull/11934),
  [RCCL dma-buf offset 수정](https://github.com/ROCm/rocm-systems/pull/14699)
- MLNX_OFED: [4.9 LTS General Support](https://docs.nvidia.com/networking/display/mlnxofedv492260/general+support+in+mlnx_ofed),
  [CX3 on Ubuntu 20.04 (DKMS 실패)](https://forums.developer.nvidia.com/t/connectx-3-on-ubuntu-20-04/206201)
- 탐지 방식: [UCX ib_md.c](https://github.com/openucx/ucx/blob/master/src/uct/ib/base/ib_md.c)
