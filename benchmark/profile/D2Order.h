#pragma once
// D2 (gpu/DP_PLAN.md): order-sensitivity experiment on the real aligner. Every switch at its default reproduces upstream.
//   GA_D2_TIE   0 upstream heap; ties in (component, score) broken by: 1 LIFO, 2 FIFO, 3 smallest node, 4 largest node
//   GA_D2_WAVE  0 upstream; 1 / 2 process everything queued as one parallel wave (outgoing edges appear after the wave);
//               band cut with the minimum known 1 at the start / 2 at the end of the wave
#include <cstdint>
#include <cstdlib>
#include <unordered_map>
#include <vector>

namespace D2 {
inline int env(const char* name) { const char* v = std::getenv(name); return v ? std::atoi(v) : 0; }
inline const int tie = env("GA_D2_TIE");
inline const int wave = env("GA_D2_WAVE");
inline thread_local uint64_t sequence = 0;

inline uint64_t mix(uint64_t h, uint64_t v)
{
	h ^= v + 0x9e3779b97f4a7c15ULL + (h << 6) + (h >> 2);
	h *= 0xff51afd7ed558ccdULL;
	return h ^ (h >> 32);
}

struct Regions { // connected regions of one slice, over the edges that were actually queued
	std::unordered_map<uint64_t, uint64_t> parent;
	uint64_t find(uint64_t x)
	{
		auto [it, added] = parent.emplace(x, x);
		if (added || it->second == x) return x;
		return it->second = find(it->second);
	}
	void join(uint64_t a, uint64_t b) { a = find(a); b = find(b); if (a != b) parent[a] = b; }
};

struct Totals {
	uint64_t waves = 0, maxWaves = 0, regions = 0, largestRegion = 0, sccVisits = 0;
	uint64_t tableHash = 0, orderHash = 0, positionHash = 0, nodeSetHash = 0;
};
inline thread_local Totals t;
}
