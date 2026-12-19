// G5 Assess: splits GfaGraph::LoadFromFile cost into decompression and parsing.
// Links the upstream GfaGraph.o / DNAString.o objects unchanged.
#include <chrono>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <iostream>
#include <string>
#include <zstr.hpp>
#include "GfaGraph.h"
#include "GaGfaLoad.h"
#include "ThreadReadAssertion.h"

#include <stdexcept>
#include "CommonUtils.h"
namespace CommonUtils {
InvalidGraphException::InvalidGraphException(const char* c) : std::runtime_error(c) {}
InvalidGraphException::InvalidGraphException(std::string c) : std::runtime_error(c) {} }
void ThreadReadAssertion::assertFailed(const char* expr, const char* file, int line) { fprintf(stderr, "assert %s %s:%d\n", expr, file, line); abort(); }

static double now() { return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count(); }

int main(int argc, char** argv)
{
	std::string what = argv[1], file = argv[2];
	double t0 = now();
	if (what == "inflate") {
		zstr::ifstream in { file };
		std::vector<char> buf(1 << 20);
		size_t total = 0;
		while (in) { in.read(buf.data(), buf.size()); total += in.gcount(); }
		printf("LOADASSESS what=inflate bytes=%zu ms=%.1f\n", total, (now() - t0) * 1000);
	} else if (what == "getline") {
		std::ifstream in { file };
		std::string line; size_t lines = 0, s = 0, l = 0, bytes = 0;
		while (std::getline(in, line)) { lines++; bytes += line.size() + 1; if (!line.empty()) { if (line[0] == 'S') s++; else if (line[0] == 'L') l++; } }
		printf("LOADASSESS what=getline lines=%zu S=%zu L=%zu bytes=%zu ms=%.1f\n", lines, s, l, bytes, (now() - t0) * 1000);
	} else if (what == "fast") {
		// GaGfaLoad::load honours GA_GFALOAD_MODE / GA_GFALOAD_VERIFY / GA_GFALOAD_THREADS.
		auto g = GaGfaLoad::load(file);
		printf("LOADASSESS what=fast file=%s nodes=%zu edges=%zu bp=%zu ms=%.1f\n", file.c_str(), g.nodes.size(), g.edges.size(), g.totalBp(), (now() - t0) * 1000);
	} else if (what == "load") {
		auto g = GfaGraph::LoadFromFile(file);
		double t1 = now();
		printf("LOADASSESS what=load file=%s nodes=%zu edges=%zu bp=%zu ms=%.1f\n", file.c_str(), g.nodes.size(), g.edges.size(), g.totalBp(), (t1 - t0) * 1000);
	}
	return 0;
}
