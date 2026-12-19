# Inserts env-controlled review hooks (poison, delays, mutations) into a COPY of the G7 sources.
import sys, pathlib
src = pathlib.Path(sys.argv[1])
def sub(path, old, new, count=1):
    p = src / path
    t = p.read_text()
    assert t.count(old) == count, (path, old, t.count(old))
    p.write_text(t.replace(old, new))

hook = r'''
#include <thread>
#include <chrono>
namespace ReviewHook {
	inline bool mut(const char* name) { const char* m = std::getenv("GA_REVIEW_MUT"); return m != nullptr && std::strstr(m, name) != nullptr; }
	inline long num(const char* name) { const char* v = std::getenv(name); return v ? std::atol(v) : 0; }
	inline bool poison() { return num("GA_REVIEW_POISON") != 0; }
}
'''
# ---------------- GpuMinimizer.cu
sub("GpuMinimizer.cu", "#include <mutex>\n", "#include <mutex>\n#include <cstring>\n#include <cstdlib>\n" + hook, 1)
sub("GpuMinimizer.cu", "\t\tMCK(cudaMalloc(&pointer, std::max<size_t>(1, count) * sizeof(T)));\n\t\treturn pointer;",
    "\t\tMCK(cudaMalloc(&pointer, std::max<size_t>(1, count) * sizeof(T)));\n\t\tif (ReviewHook::poison()) { MCK(cudaMemset(pointer, 0xA5, std::max<size_t>(1, count) * sizeof(T))); MCK(cudaDeviceSynchronize()); }\n\t\treturn pointer;")
sub("GpuMinimizer.cu", "\t\t\t\t\tMCK(cudaEventSynchronize(copyDone[p.chunk % 2]));\n",
    "\t\t\t\t\tMCK(cudaEventSynchronize(copyDone[p.chunk % 2]));\n\t\t\t\t\tif (long d = ReviewHook::num(\"GA_REVIEW_MERGE_DELAY_MS\")) std::this_thread::sleep_for(std::chrono::milliseconds(d));\n")
sub("GpuMinimizer.cu", "\t\t\t\tMCK(cudaStreamWaitEvent(0, copyDone[slot], 0));\n",
    "\t\t\t\tif (!ReviewHook::mut(\"noevent\")) MCK(cudaStreamWaitEvent(0, copyDone[slot], 0));\n")
sub("GpuMinimizer.cu", "\t\t\t\t\tmergeChanged.wait(lock, [&]() { return mergedChunks + 1 >= c; });\n",
    "\t\t\t\t\tif (!ReviewHook::mut(\"nomergewait\")) mergeChanged.wait(lock, [&]() { return mergedChunks + 1 >= c; });\n")
sub("GpuMinimizer.cu", "\t\t\t\tMCK(cudaStreamWaitEvent(copyStream, packDone[slot], 0));\n",
    "\t\t\t\tif (!ReviewHook::mut(\"nopackwait\")) MCK(cudaStreamWaitEvent(copyStream, packDone[slot], 0));\n\t\t\t\tif (long us = ReviewHook::num(\"GA_REVIEW_COPY_DELAY_US\")) { reviewSpinKernel<<<1, 1, 0, copyStream>>>((long long)us * 1700); MCK(cudaGetLastError()); }\n")
sub("GpuMinimizer.cu", "\ttemplate <typename T>\n\tT* deviceAlloc(size_t count)",
    "\t__global__ void reviewSpinKernel(long long cycles) { const long long start = clock64(); while (clock64() - start < cycles) { } }\n\n\ttemplate <typename T>\n\tT* deviceAlloc(size_t count)")
# ---------------- GpuIndex.cu
sub("GpuIndex.cu", "#include <mutex>\n", "#include <mutex>\n" + hook, 1)
sub("GpuIndex.cu", "\t\t\t\t\thits++;\n\t\t\t\t\treturn pointer;",
    "\t\t\t\t\thits++;\n\t\t\t\t\tif (ReviewHook::poison()) { CK(cudaMemset(pointer, 0x5A, idleSizeOf(pointer))); CK(cudaDeviceSynchronize()); }\n\t\t\t\t\treturn pointer;")
sub("GpuIndex.cu", "\t\t\tsizes[pointer] = bytes;\n\t\t\tliveBytes += bytes;\n\t\t\tmallocBytes += bytes;\n\t\t\treturn pointer;",
    "\t\t\tsizes[pointer] = bytes;\n\t\t\tliveBytes += bytes;\n\t\t\tmallocBytes += bytes;\n\t\t\tif (ReviewHook::poison()) { CK(cudaMemset(pointer, 0xA5, bytes)); CK(cudaDeviceSynchronize()); }\n\t\t\treturn pointer;")
sub("GpuIndex.cu", "\t\tvoid flush()\n", "\t\tsize_t idleSizeOf(void* p) { return sizes.at(p); }\n\t\tvoid flush()\n")
# pinned pool: poison slot on acquire; mutation earlyrelease
sub("GpuIndex.cu", "\t\t\t\tslot->words = grown;\n\t\t\t}\n\t\t\treturn slot;",
    "\t\t\t\tslot->words = grown;\n\t\t\t}\n\t\t\tif (ReviewHook::poison()) std::memset(slot->data, 0xC3, slot->words * sizeof(uint64_t));\n\t\t\treturn slot;")
sub("GpuIndex.cu", "\t\t\tsink.allocate(unique, &startHost, &kmerHost);\n\t\t\tstd::memcpy(startHost, slot->data, startWords * sizeof(uint64_t));",
    "\t\t\tif (ReviewHook::mut(\"earlyrelease\")) { pinnedPool.release(slot); std::this_thread::sleep_for(std::chrono::milliseconds(ReviewHook::num(\"GA_REVIEW_COPYOUT_DELAY_MS\"))); }\n\t\t\tsink.allocate(unique, &startHost, &kmerHost);\n\t\t\tstd::memcpy(startHost, slot->data, startWords * sizeof(uint64_t));")
sub("GpuIndex.cu", "\t\t\tpinnedPool.release(slot);\n\t\t\tstats.copyOutMs",
    "\t\t\tif (!ReviewHook::mut(\"earlyrelease\")) pinnedPool.release(slot);\n\t\t\tstats.copyOutMs")
print("ok")
