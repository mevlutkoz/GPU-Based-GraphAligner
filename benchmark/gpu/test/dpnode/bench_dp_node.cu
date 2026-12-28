// Device check and raw throughput of GaDpNode.h on recorded node calculations. Data stays in VRAM: no transfer, queue or wave launch cost.
// Usage: bench_dp_node <capture.bin> <copies> <0 all | 1 seed nodes | 2 other nodes>
#include "GaDpNode.h"
#include <cuda_runtime.h>
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <vector>
using namespace gadp;
#define CK(x) do { cudaError_t e = (x); if (e != cudaSuccess) { printf("%s: %s\n", #x, cudaGetErrorString(e)); exit(2); } } while (0)

template <int X> __global__ void run(const Input* in, const uint32_t* first, const Edge* edges, State* own, Result* out, uint32_t n, uint32_t total)
{
	for (uint32_t t = blockIdx.x * blockDim.x + threadIdx.x; t < total; t += gridDim.x * blockDim.x)
	{
		const uint32_t i = t % n;
		State s = in[i].own;
		out[t] = calculateNode<X>(in[i], s, edges + first[i]);
		own[t] = s;
	}
}

__global__ void compare(const State* own, const Result* out, const State* eOwn, const Result* eOut, uint32_t n, uint32_t total, uint32_t* bad)
{
	const uint32_t t = blockIdx.x * blockDim.x + threadIdx.x;
	if (t >= total) return;
	const State& a = own[t]; const State& b = eOwn[t % n];
	const Result& p = out[t]; const Result& q = eOut[t % n];
	const bool ok = a.exists == b.exists && same(a.start, b.start) && same(a.stop, b.stop) && a.HP == b.HP && a.HN == b.HN
		&& p.minScore == q.minScore && p.minOffset == q.minOffset && p.maxX == q.maxX && p.columns == q.columns;
	if (!ok) atomicAdd(bad, 1);
}

template <class T> T* upload(const std::vector<T>& v) { T* p; CK(cudaMalloc(&p, v.size() * sizeof(T))); CK(cudaMemcpy(p, v.data(), v.size() * sizeof(T), cudaMemcpyHostToDevice)); return p; }

int main(int argc, char** argv)
{
	std::ifstream f(argv[1], std::ios::binary);
	const uint32_t copies = atoi(argv[2]);
	const int subset = argc > 3 ? atoi(argv[3]) : 0;
	std::vector<Input> in; std::vector<uint32_t> first; std::vector<Edge> edges; std::vector<State> own; std::vector<Result> res;
	Input x; uint64_t columns = 0;
	while (f.read((char*)&x, sizeof x))
	{
		std::vector<Edge> e(x.edges); State s; Result r;
		f.read((char*)e.data(), e.size() * sizeof(Edge)); f.read((char*)&s, sizeof s); f.read((char*)&r, sizeof r);
		if (!f) return 1;
		if ((subset == 1 && x.extra.end == NoScore) || (subset == 2 && x.extra.end != NoScore)) continue;
		in.push_back(x); first.push_back(edges.size()); edges.insert(edges.end(), e.begin(), e.end()); own.push_back(s); res.push_back(r); columns += r.columns;
	}
	const uint32_t n = in.size(), total = n * copies;
	auto* dIn = upload(in); auto* dFirst = upload(first); auto* dEdges = upload(edges); auto* dOwn = upload(own); auto* dRes = upload(res);
	State* o; Result* r; uint32_t* bad;
	CK(cudaMalloc(&o, total * sizeof(State))); CK(cudaMalloc(&r, total * sizeof(Result))); CK(cudaMalloc(&bad, 4));
	for (int mode = 0; mode < 2; mode++)
	{
		CK(cudaMemset(o, 0xff, total * sizeof(State))); CK(cudaMemset(r, 0xff, total * sizeof(Result))); CK(cudaMemset(bad, 0, 4));
		std::vector<double> ms;
		for (int k = 0; k < 11; k++)
		{
			CK(cudaDeviceSynchronize());
			const auto t = std::chrono::steady_clock::now();
			if (mode) run<1><<<224, 128>>>(dIn, dFirst, dEdges, o, r, n, total); else run<0><<<224, 128>>>(dIn, dFirst, dEdges, o, r, n, total);
			CK(cudaDeviceSynchronize());
			if (k) ms.push_back(std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t).count());
		}
		compare<<<(total + 255) / 256, 256>>>(o, r, dOwn, dRes, n, total, bad);
		uint32_t b; CK(cudaMemcpy(&b, bad, 4, cudaMemcpyDeviceToHost));
		std::sort(ms.begin(), ms.end());
		printf("xmode %d nodes %u differences %u | median %.2f ms (%.2f-%.2f) | %.4f ns/column | %.1f M nodes/s\n", mode, total, b, ms[ms.size() / 2], ms.front(), ms.back(),
			ms[ms.size() / 2] * 1e6 / ((double)columns * copies), total / ms[ms.size() / 2] / 1e3);
		if (b) return 1;
	}
	// Negative control: one corrupted expected record must be reported once per copy.
	res[0].maxX++; auto* dWrong = upload(res); CK(cudaMemset(bad, 0, 4));
	compare<<<(total + 255) / 256, 256>>>(o, r, dOwn, dWrong, n, total, bad);
	uint32_t b; CK(cudaMemcpy(&b, bad, 4, cudaMemcpyDeviceToHost));
	printf("negative control: %u (expected %u)\n", b, copies);
	return b != copies;
}
