// G8 B2 Assess: cost of making a fresh (untouched) host destination usable for DMA.
// Compares: memset (first touch) vs cudaHostRegister on untouched memory vs register after touch, and D2H into each.
// Usage: hostreg <GiB> <threads>
#include <cuda_runtime.h>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <thread>
#include <vector>
#include <sys/mman.h>
using Clock = std::chrono::steady_clock;
static double ms(Clock::time_point a) { return std::chrono::duration<double, std::milli>(Clock::now() - a).count(); }
#define CK(x) do { cudaError_t e = (x); if (e != cudaSuccess) { std::fprintf(stderr, "%s: %s\n", #x, cudaGetErrorString(e)); std::exit(1); } } while (0)
static void* fresh(size_t bytes) { void* p = mmap(nullptr, bytes, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0); if (p == MAP_FAILED) std::exit(2); return p; }
static void parallelTouch(char* p, size_t bytes, int threads)
{
	std::vector<std::thread> pool;
	for (int t = 0; t < threads; t++) pool.emplace_back([=]() { size_t a = bytes * t / threads, b = bytes * (t + 1) / threads; std::memset(p + a, 0, b - a); });
	for (auto& th : pool) th.join();
}
int main(int argc, char** argv)
{
	const size_t bytes = size_t(std::atof(argc > 1 ? argv[1] : "2") * (1ull << 30));
	const int threads = argc > 2 ? std::atoi(argv[2]) : 20;
	CK(cudaFree(nullptr));
	void* device = nullptr;
	CK(cudaMalloc(&device, bytes));
	CK(cudaMemset(device, 1, bytes));
	CK(cudaDeviceSynchronize());
	const double gb = bytes / 1e9;
	for (int rep = 0; rep < 2; rep++)
	{
		{   // A: parallel memset first touch, then pageable D2H
			char* p = (char*)fresh(bytes); auto t = Clock::now(); parallelTouch(p, bytes, threads); double touch = ms(t);
			t = Clock::now(); CK(cudaMemcpy(p, device, bytes, cudaMemcpyDeviceToHost)); double copy = ms(t);
			std::printf("HOSTREG rep=%d kind=touch_then_pageable_d2h gb=%.2f touch_ms=%.1f d2h_ms=%.1f d2h_gbps=%.2f total_ms=%.1f\n", rep, gb, touch, copy, gb / copy * 1e3, touch + copy);
			munmap(p, bytes);
		}
		{   // B: register untouched memory, D2H, unregister
			char* p = (char*)fresh(bytes); auto t = Clock::now(); CK(cudaHostRegister(p, bytes, cudaHostRegisterDefault)); double reg = ms(t);
			t = Clock::now(); CK(cudaMemcpy(p, device, bytes, cudaMemcpyDeviceToHost)); double copy = ms(t);
			t = Clock::now(); CK(cudaHostUnregister(p)); double unreg = ms(t);
			std::printf("HOSTREG rep=%d kind=register_untouched gb=%.2f register_ms=%.1f d2h_ms=%.1f d2h_gbps=%.2f unregister_ms=%.1f total_ms=%.1f\n", rep, gb, reg, copy, gb / copy * 1e3, unreg, reg + copy + unreg);
			munmap(p, bytes);
		}
		{   // C: parallel touch, register, D2H, unregister
			char* p = (char*)fresh(bytes); auto t = Clock::now(); parallelTouch(p, bytes, threads); double touch = ms(t);
			t = Clock::now(); CK(cudaHostRegister(p, bytes, cudaHostRegisterDefault)); double reg = ms(t);
			t = Clock::now(); CK(cudaMemcpy(p, device, bytes, cudaMemcpyDeviceToHost)); double copy = ms(t);
			t = Clock::now(); CK(cudaHostUnregister(p)); double unreg = ms(t);
			std::printf("HOSTREG rep=%d kind=touch_register gb=%.2f touch_ms=%.1f register_ms=%.1f d2h_ms=%.1f d2h_gbps=%.2f unregister_ms=%.1f total_ms=%.1f\n", rep, gb, touch, reg, copy, gb / copy * 1e3, unreg, touch + reg + copy + unreg);
			munmap(p, bytes);
		}
		{   // D: pinned staging (cudaMallocHost, reused) + parallel memcpy into a fresh destination (= current merge)
			char* stage = nullptr; CK(cudaMallocHost(&stage, bytes)); CK(cudaMemcpy(stage, device, bytes, cudaMemcpyDeviceToHost));
			char* p = (char*)fresh(bytes);
			auto t = Clock::now(); CK(cudaMemcpy(stage, device, bytes, cudaMemcpyDeviceToHost)); double copy = ms(t);
			t = Clock::now();
			std::vector<std::thread> pool;
			for (int th = 0; th < threads; th++) pool.emplace_back([=]() { size_t a = bytes * th / threads, b = bytes * (th + 1) / threads; std::memcpy(p + a, stage + a, b - a); });
			for (auto& x : pool) x.join();
			double merge = ms(t);
			std::printf("HOSTREG rep=%d kind=pinned_stage_merge_fresh gb=%.2f d2h_ms=%.1f d2h_gbps=%.2f merge_ms=%.1f merge_gbps=%.2f total_ms=%.1f\n", rep, gb, copy, gb / copy * 1e3, merge, gb / merge * 1e3, copy + merge);
			munmap(p, bytes);
			// E: same merge into a fresh destination advised for transparent huge pages (THP mode madvise)
			p = (char*)fresh(bytes);
			const int advised = madvise(p, bytes, MADV_HUGEPAGE);
			t = Clock::now();
			std::vector<std::thread> pool2;
			for (int th = 0; th < threads; th++) pool2.emplace_back([=]() { size_t a = bytes * th / threads, b = bytes * (th + 1) / threads; std::memcpy(p + a, stage + a, b - a); });
			for (auto& x : pool2) x.join();
			merge = ms(t);
			std::printf("HOSTREG rep=%d kind=pinned_stage_merge_fresh_thp gb=%.2f madvise_rc=%d merge_ms=%.1f merge_gbps=%.2f\n", rep, gb, advised, merge, gb / merge * 1e3);
			// F: memset of a fresh THP destination (first touch cost alone)
			munmap(p, bytes);
			p = (char*)fresh(bytes); madvise(p, bytes, MADV_HUGEPAGE);
			t = Clock::now(); parallelTouch(p, bytes, threads); double touch = ms(t);
			std::printf("HOSTREG rep=%d kind=touch_thp gb=%.2f touch_ms=%.1f\n", rep, gb, touch);
			munmap(p, bytes); CK(cudaFreeHost(stage));
		}
	}
	CK(cudaFree(device));
}
