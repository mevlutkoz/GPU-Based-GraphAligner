// PCIe copy bandwidth for the host memory kinds used by the index pipeline (G7 Assess).
// Usage: pcie_bw <MiB> <chunk MiB> <reps>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cuda_runtime.h>
#define CK(x) do { cudaError_t e = (x); if (e != cudaSuccess) { printf("CUDA %s at %d\n", cudaGetErrorString(e), __LINE__); exit(1); } } while (0)
static double now() { return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count(); }
static void run(const char* name, char* host, char* dev, size_t bytes, size_t chunk, int reps)
{
	for (int dir = 0; dir < 2; dir++)
	{
		double best = 1e9, sum = 0;
		for (int r = 0; r < reps; r++)
		{
			CK(cudaDeviceSynchronize());
			double t = now();
			for (size_t off = 0; off < bytes; off += chunk)
			{
				size_t n = bytes - off < chunk ? bytes - off : chunk;
				if (dir == 0) CK(cudaMemcpy(dev + off, host + off, n, cudaMemcpyHostToDevice));
				else CK(cudaMemcpy(host + off, dev + off, n, cudaMemcpyDeviceToHost));
			}
			CK(cudaDeviceSynchronize());
			double s = now() - t; best = s < best ? s : best; sum += s;
		}
		printf("PCIEBW kind=%s dir=%s bytes=%zu chunk=%zu reps=%d best_gbps=%.2f mean_gbps=%.2f\n", name, dir == 0 ? "h2d" : "d2h", bytes, chunk, reps,
			bytes / best / 1e9, bytes * reps / sum / 1e9);
	}
}
int main(int argc, char** argv)
{
	size_t bytes = std::strtoull(argv[1], nullptr, 10) << 20, chunk = std::strtoull(argv[2], nullptr, 10) << 20; int reps = atoi(argv[3]);
	CK(cudaSetDevice(0)); CK(cudaFree(nullptr));
	char* dev; CK(cudaMalloc(&dev, bytes));
	char* pinned; CK(cudaMallocHost(&pinned, bytes)); memset(pinned, 1, bytes);
	run("cudaMallocHost", pinned, dev, bytes, chunk, reps);
	CK(cudaFreeHost(pinned));
	char* pageable = (char*)malloc(bytes); memset(pageable, 1, bytes);
	run("pageable_touched", pageable, dev, bytes, chunk, reps);
	double t = now();
	CK(cudaHostRegister(pageable, bytes, cudaHostRegisterDefault));
	printf("PCIEBW register_ms=%.1f bytes=%zu\n", (now() - t) * 1000, bytes);
	run("hostRegister", pageable, dev, bytes, chunk, reps);
	CK(cudaHostUnregister(pageable));
	free(pageable);
	return 0;
}
