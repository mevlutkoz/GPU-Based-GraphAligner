// Lap timer for the graph-build phase (Assess step). Prints "GBUILD <name> ms=<x>" to stderr at each lap
// and opens a matching NVTX range in the profiling build. Cost: one steady_clock read per lap (a few per run).
#ifndef GaTiming_h
#define GaTiming_h

#include <chrono>
#include <cstdio>
#include "GaNvtx.h"

class GaLapTimer
{
public:
	explicit GaLapTimer(const char* first) : last(std::chrono::steady_clock::now()) { GA_RANGE_PUSH(first); }
	void lap(const char* name, const char* next = nullptr)
	{
		const auto now = std::chrono::steady_clock::now();
		GA_RANGE_POP();
		std::fprintf(stderr, "GBUILD %s ms=%.1f\n", name, std::chrono::duration<double, std::milli>(now - last).count());
		last = now;
		if (next != nullptr) { GA_RANGE_PUSH(next); } else { GA_RANGE_PUSH("gb_untimed"); }
	}
	~GaLapTimer() { GA_RANGE_POP(); }
private:
	std::chrono::steady_clock::time_point last;
};

#endif
