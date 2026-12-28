#pragma once
// G9: DP jobs of the aligner on the GPU. Many aligner threads call run() at the same time; one server thread drives the device.
#include "GaDpSlice.h"
#include <cstddef>
#include <vector>

namespace gadpu {
struct SliceIn { uint64_t eq[4]; gadp::WS seed; uint32_t seeds, seedCount; };
struct JobIn { std::vector<SliceIn> slices; std::vector<uint32_t> seeds; int32_t errorCost, xdrop; };
struct SliceOut { gadp::SliceResult r; std::vector<uint32_t> node; std::vector<gadp::Record> record; }; // nodes in the order they were added
struct GraphArrays { std::vector<uint64_t> bases, ambiguous; std::vector<uint32_t> component, onlyIn, outFirst, out; std::vector<uint8_t> length; uint32_t firstAmbiguous; };

inline uint32_t limit(uint32_t lanes) { return lanes + lanes / 4; } // jobs accepted at the same time
bool start(const GraphArrays& graph, uint32_t lanes); // false: not enough memory, nothing runs on the GPU
bool enabled();
bool reserve();                                       // a place for one job; false: not running or enough work, use the CPU
bool run(const JobIn& in, std::vector<SliceOut>& out); // after reserve(); blocks; false: over the capacity, use the CPU
void stop();                                          // prints the GPUDP line; a CUDA error during the run hands all jobs back to the CPU and prints GPUDP error
}
