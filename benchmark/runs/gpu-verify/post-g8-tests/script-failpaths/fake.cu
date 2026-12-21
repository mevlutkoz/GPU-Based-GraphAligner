#include <cstdio>
#include <cuda_runtime.h>
int main() { cudaFree(0); std::printf(MSG "\n"); return RC; }
