// NVTX ranges for Nsight Systems timelines. Active only when compiled with -DGA_NVTX (profiling build);
// otherwise the macros expand to nothing and the measured binary is unchanged.
#ifndef GaNvtx_h
#define GaNvtx_h

#ifdef GA_NVTX
#include <nvtx3/nvToolsExt.h>
struct GaNvtxRange
{
	explicit GaNvtxRange(const char* name) { nvtxRangePushA(name); }
	~GaNvtxRange() { nvtxRangePop(); }
	GaNvtxRange(const GaNvtxRange&) = delete;
	GaNvtxRange& operator=(const GaNvtxRange&) = delete;
};
#define GA_NVTX_CAT2(a, b) a##b
#define GA_NVTX_CAT(a, b) GA_NVTX_CAT2(a, b)
#define GA_RANGE(name) GaNvtxRange GA_NVTX_CAT(gaNvtxRange, __LINE__)(name)
#define GA_RANGE_PUSH(name) nvtxRangePushA(name)
#define GA_RANGE_POP() nvtxRangePop()
#else
#define GA_RANGE(name) do {} while (0)
#define GA_RANGE_PUSH(name) do {} while (0)
#define GA_RANGE_POP() do {} while (0)
#endif

#endif
