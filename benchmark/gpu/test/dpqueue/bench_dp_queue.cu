// Replays recorded queue operations (profile/instrument_d4trace.py) with GaDpQueue.h, one slice per lane at a time, and checks that
// every popped node equals the one upstream popped. Lanes take the next slice from a shared counter. Data stays in VRAM.
// Leaves out: node calculation, waves, result lookup, graph access, table output, transfers. So the rate is an upper bound for a real lane.
// Usage: bench_dp_queue <trace.bin> <copies>
#include "GaDpQueue.h"
#include <cuda_runtime.h>
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <functional>
#include <vector>
using namespace gadp;
#define CK(x) do { cudaError_t e = (x); if (e != cudaSuccess) { printf("%s: %s\n", #x, cudaGetErrorString(e)); exit(2); } } while (0)
struct Op { uint32_t node, component; int32_t score; };
struct Stats { uint32_t next, bad, failed, pad; unsigned long long pops; };
constexpr uint32_t Pop = 1u << 31;

template <uint32_t Stride>
GA_HD bool replay(Queue<Stride>& q, const Op* op, const Op* end, uint32_t stamp, unsigned long long& pops)
{
	q.begin(stamp);
	for (; op != end; op++)
	{
		if (op->node & Pop)
		{
			if (q.size == 0 || q.topNode() != (op->node & ~Pop)) return false;
			q.pop();
			pops++;
		}
		else
		{
			uint32_t edge = 0;
			q.insert(op->node, op->component, op->score, edge);
			if (q.failed) return false;
		}
	}
	return q.size == 0;
}

struct Arrays { uint64_t* order; uint32_t* heapSlot; uint64_t* table; uint32_t* node; uint32_t* count; uint32_t capacity, tableSize; };
template <uint32_t Stride> GA_HD Queue<Stride> laneQueue(const Arrays& a, uint32_t lane)
{
	const size_t block = lane / Stride, in = lane % Stride;
	const size_t c = block * a.capacity * Stride + in, t = block * a.tableSize * Stride + in;
	Queue<Stride> q;
	q.order = a.order + c; q.heapSlot = a.heapSlot + c; q.node = a.node + c; q.count = a.count + c; q.table = a.table + t;
	q.tableMask = a.tableSize - 1; q.slotCapacity = q.heapCapacity = a.capacity;
	return q;
}

template <uint32_t Stride> __global__ void run(Arrays a, const Op* ops, const size_t* first, uint32_t slices, uint32_t total, Stats* st)
{
	Queue<Stride> q = laneQueue<Stride>(a, blockIdx.x * blockDim.x + threadIdx.x);
	unsigned long long pops = 0;
	for (;;)
	{
		const uint32_t t = atomicAdd(&st->next, 1);
		if (t >= total) break;
		const uint32_t s = t % slices;
		if (!replay(q, ops + first[s], ops + first[s + 1], t + 1, pops)) atomicAdd(q.failed ? &st->failed : &st->bad, 1);
	}
	atomicAdd(&st->pops, pops);
}

template <class T> T* device(size_t n) { T* p; CK(cudaMalloc(&p, n * sizeof(T))); return p; }
template <class T> T* upload(const std::vector<T>& v) { T* p = device<T>(v.size()); CK(cudaMemcpy(p, v.data(), v.size() * sizeof(T), cudaMemcpyHostToDevice)); return p; }

int main(int argc, char** argv)
{
	std::ifstream f(argv[1], std::ios::binary);
	const uint32_t copies = atoi(argv[2]);
	std::vector<Op> ops; std::vector<size_t> first { 0 };
	uint32_t n, capacity = 0; size_t pops = 0;
	while (f.read((char*)&n, 4))
	{
		ops.resize(ops.size() + n);
		f.read((char*)(ops.data() + first.back()), n * sizeof(Op));
		if (!f) { printf("truncated trace\n"); return 1; }
		uint32_t inserts = 0;
		for (size_t i = first.back(); i < ops.size(); i++) if (ops[i].node & Pop) pops++; else inserts++;
		capacity = std::max(capacity, inserts);
		first.push_back(ops.size());
	}
	const uint32_t slices = first.size() - 1;
	if (!slices) { printf("empty trace\n"); return 1; }
	uint32_t tableSize = 1024;
	while (tableSize < capacity * 2) tableSize *= 2;
	printf("slices %u | pops %zu | inserts %zu | capacity per lane %u, table %u\n", slices, pops, ops.size() - pops, capacity, tableSize);

	// Host: same code, one thread
	{
		std::vector<uint64_t> order(capacity), table(tableSize); std::vector<uint32_t> hs(capacity), node(capacity), count(capacity);
		const Arrays a { order.data(), hs.data(), table.data(), node.data(), count.data(), capacity, tableSize };
		Queue<1> q = laneQueue<1>(a, 0);
		unsigned long long p = 0; uint32_t bad = 0;
		const auto t = std::chrono::steady_clock::now();
		for (uint32_t s = 0; s < slices; s++) bad += !replay(q, ops.data() + first[s], ops.data() + first[s + 1], s + 1, p);
		const double ns = std::chrono::duration<double, std::nano>(std::chrono::steady_clock::now() - t).count();
		printf("host 1 thread: wrong slices %u | %.1f ns per pop\n", bad, ns / p);
		if (bad) return 1;
	}
	const Op* dOps = upload(ops); const size_t* dFirst = upload(first); Stats* st = device<Stats>(1);
	const uint32_t total = slices * copies;
	size_t freeBytes, all; CK(cudaMemGetInfo(&freeBytes, &all));
	const size_t perLane = (size_t)capacity * 20 + (size_t)tableSize * 8;
	for (uint32_t lanes : { 512u, 1024u, 2048u, 4096u, 8192u })
	{
		if (perLane * lanes > freeBytes * 9 / 10) { printf("lanes %u: %.1f GiB needed, skipped\n", lanes, perLane * lanes / 1073741824.0); break; }
		Arrays a { device<uint64_t>((size_t)capacity * lanes), device<uint32_t>((size_t)capacity * lanes), device<uint64_t>((size_t)tableSize * lanes),
			device<uint32_t>((size_t)capacity * lanes), device<uint32_t>((size_t)capacity * lanes), capacity, tableSize };
		for (int layout = 0; layout < 2; layout++)
		{
			std::vector<double> ms; Stats r {};
			for (int k = 0; k < 4; k++)
			{
				CK(cudaMemset(st, 0, sizeof(Stats))); CK(cudaMemset(a.table, 0, (size_t)tableSize * lanes * 8)); CK(cudaDeviceSynchronize());
				const auto t = std::chrono::steady_clock::now();
				if (layout) run<32><<<lanes / 128, 128>>>(a, dOps, dFirst, slices, total, st); else run<1><<<lanes / 128, 128>>>(a, dOps, dFirst, slices, total, st);
				CK(cudaDeviceSynchronize());
				if (k) ms.push_back(std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t).count());
				CK(cudaMemcpy(&r, st, sizeof r, cudaMemcpyDeviceToHost));
				if (r.bad || r.failed || r.pops != (unsigned long long)pops * copies) { printf("DIFFERENCE bad %u failed %u pops %llu\n", r.bad, r.failed, r.pops); return 1; }
			}
			std::sort(ms.begin(), ms.end());
			printf("lanes %5u %-11s wrong slices 0 | %.1f ms (%.1f-%.1f) | %.1f M pops/s\n", lanes, layout ? "interleaved" : "contiguous", ms[1], ms.front(), ms.back(), r.pops / ms[1] / 1e3);
		}
		for (void* p : { (void*)a.order, (void*)a.heapSlot, (void*)a.table, (void*)a.node, (void*)a.count }) CK(cudaFree(p));
	}
	// Negative control: two swapped pops in one slice must be reported.
	std::vector<Op> m = ops;
	size_t x = first[1]; while (x-- > first[0] && !(m[x].node & Pop)) {}
	m[x].node ^= 1;
	std::vector<uint64_t> order(capacity), table(tableSize); std::vector<uint32_t> hs(capacity), node(capacity), count(capacity);
	Queue<1> q = laneQueue<1>(Arrays { order.data(), hs.data(), table.data(), node.data(), count.data(), capacity, tableSize }, 0);
	unsigned long long p = 0;
	printf("negative control: changed pop %s\n", replay(q, m.data(), m.data() + first[1], 1, p) ? "MISSED" : "reported");
	return 0;
}
