// Independent reviewer harness for GaGraphBuild.h (not the engineer's code).
// Builds the same AlignmentGraph with (a) GaGraphBuild::addNodes and (b) the upstream AddNode loop,
// then compares EVERY member of AlignmentGraph with the reviewer's own comparator (and also runs the
// engineer's GaGraphBuild::compare for comparison of sensitivity).
//   harness unit <seed> <rounds>   : in-memory nodes of every length 1..300 x patterns, random breakpoints
//   harness gfa <file.gfa[.gz]>    : load a GFA exactly like BuildFromGFA, add edges, Finalize, compare
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <memory>
#include <string>
#include <thread>
#include <vector>
#include <random>
#include <iostream>
#include <fstream>
#include <sstream>
#include <tuple>
#include <unordered_map>
#include <unordered_set>
#include <set>
#include <functional>
#include <iterator>
#include <queue>
#include <stdexcept>
#include <sched.h>
#include <phmap.h>
#define private public
#include "RankBitvector.h"
#include "DNAString.h"
#include "AlignmentGraph.h"
#include "GfaGraph.h"
#undef private
#include "GaGraphBuild.h"

static_assert(sizeof(AlignmentGraph) == 24 + 24 * 5 + 40 + 40 + 24 * 7 + 40 + 24 * 2, "AlignmentGraph has a member the reviewer comparator does not know about");

static size_t totalMismatches = 0;
#define CHK(field) do { if (!(a.field == b.field)) { std::printf("MISMATCH stage=%s field=%s\n", stage, #field); bad++; } } while (0)
static size_t mine(const char* stage, const AlignmentGraph& a, const AlignmentGraph& b)
{
	size_t bad = 0;
	CHK(bpSize); CHK(firstAmbiguous); CHK(finalized); CHK(allNodeNamesAreNumbers);
	CHK(originalNodeName); CHK(bigraphIntermediateList); CHK(originalNodeSize); CHK(chainNumber); CHK(chainApproxPos);
	CHK(reverse); CHK(partOfStronglyConnectedComponent); CHK(componentNumber); CHK(lastDinodeLength);
	CHK(firstDinodeOffset); CHK(intermediateBigraphNodeIDs); CHK(intermediateDinodesStart);
	CHK(intermediateInEdges); CHK(intermediateOutEdges);
	if (!(a.firstOfIntermediates == b.firstOfIntermediates)) { std::printf("MISMATCH stage=%s field=firstOfIntermediates\n", stage); bad++; }
	if (a.nodeSequences.size() != b.nodeSequences.size() || (a.nodeSequences.size() && std::memcmp(a.nodeSequences.data(), b.nodeSequences.data(), a.nodeSequences.size() * sizeof(a.nodeSequences[0])) != 0)) { std::printf("MISMATCH stage=%s field=nodeSequences\n", stage); bad++; }
	if (a.ambiguousNodeSequences.size() != b.ambiguousNodeSequences.size() || (a.ambiguousNodeSequences.size() && std::memcmp(a.ambiguousNodeSequences.data(), b.ambiguousNodeSequences.data(), a.ambiguousNodeSequences.size() * sizeof(a.ambiguousNodeSequences[0])) != 0)) { std::printf("MISMATCH stage=%s field=ambiguousNodeSequences\n", stage); bad++; }
	std::printf("REVIEWCMP stage=%s result=%s bigraph=%zu intermediates=%zu normal=%zu ambiguous=%zu\n", stage, bad ? "FAIL" : "OK", a.originalNodeName.size(), a.intermediateBigraphNodeIDs.size(), a.nodeSequences.size(), a.ambiguousNodeSequences.size());
	totalMismatches += bad;
	return bad;
}

static void reference(AlignmentGraph& ref, const GfaGraph& graph, const std::vector<std::vector<size_t>>& breakpoints, size_t est)
{
	ref.ReserveNodes(graph.nodes.size() * 2, est);
	for (size_t i = 0; i < graph.nodes.size(); i++)
	{
		std::string name = graph.OriginalNodeName(i);
		{
			std::vector<size_t> bf = breakpoints[i * 2];
			bf.push_back(0); bf.push_back(graph.nodes[i].size());
			std::sort(bf.begin(), bf.end());
			ref.AddNode(i * 2, graph.nodes[i], name, false, bf);
		}
		{
			std::vector<size_t> bb = breakpoints[i * 2 + 1];
			bb.push_back(0); bb.push_back(graph.nodes[i].size());
			std::sort(bb.begin(), bb.end());
			ref.AddNode(i * 2 + 1, graph.nodes[i].reverseComplement(), name, true, bb);
		}
	}
}

static void run(const GfaGraph& graph, const std::vector<std::vector<size_t>>& breakpoints, bool withEdges)
{
	size_t est = (graph.totalBp() / 64 + graph.nodes.size() + graph.edges.size()) * 2 + 10;
	AlignmentGraph fast;
	fast.ReserveNodes(graph.nodes.size() * 2, est);
	GaGraphBuild::addNodes(fast, graph, breakpoints);
	AlignmentGraph ref;
	reference(ref, graph, breakpoints, est);
	mine("nodes", fast, ref);
	GaGraphBuild::compare("nodes", fast, ref); // engineer's comparator, for sensitivity check
	if (withEdges)
	{
		for (const auto& t : graph.edges)
		{
			int from = std::get<0>(t).id; bool fs = std::get<0>(t).end; int to = std::get<1>(t).id; bool te = std::get<1>(t).end; size_t ov = std::get<2>(t);
			size_t fromLeft = fs ? from * 2 + 1 : from * 2, fromRight = fs ? from * 2 : from * 2 + 1;
			size_t toLeft = te ? to * 2 + 1 : to * 2, toRight = te ? to * 2 : to * 2 + 1;
			fast.AddEdgeNodeId(fromRight, toRight, ov); fast.AddEdgeNodeId(toLeft, fromLeft, ov);
			ref.AddEdgeNodeId(fromRight, toRight, ov); ref.AddEdgeNodeId(toLeft, fromLeft, ov);
		}
	}
	fast.Finalize(64);
	ref.Finalize(64);
	mine("finalize", fast, ref);
	GaGraphBuild::compare("finalize", fast, ref);
}

static const char* kIupac = "YRWSKMDVHBNyrwskmdvhbn";
static char base(std::mt19937_64& r, bool lower) { char c = "ACGT"[r() % 4]; return lower ? (char)std::tolower(c) : c; }
static char amb(std::mt19937_64& r) { return kIupac[r() % 22]; }

static std::string pattern(std::mt19937_64& r, size_t L, int p)
{
	bool lower = (r() % 3) == 0;
	std::string s(L, 'A');
	for (auto& c : s) c = base(r, lower);
	switch (p)
	{
		case 0: break;                                             // clean
		case 1: s[0] = amb(r); break;                              // first base
		case 2: s[L - 1] = amb(r); break;                          // last base
		case 3: s[r() % L] = amb(r); break;                        // single, random
		case 4: for (size_t i = 64; i < L; i += 128) for (size_t j = i; j < std::min(L, i + 64); j++) s[j] = 'N'; break; // flips at 64 boundaries
		case 5: for (size_t i = 0; i < L; i++) if (r() % 4 == 0) s[i] = amb(r); break; // dense
		case 6: for (auto& c : s) c = (r() % 2) ? 'N' : 'n'; break;                   // all N
		case 7: for (size_t q : {14, 15, 16, 29, 30, 31, 32, 45, 46, 61, 62, 63, 64, 65, 127, 128}) if (q < L && r() % 2) s[q] = amb(r); break; // block edges
		case 8: { size_t a = r() % L; size_t b = std::min(L, a + 1 + r() % 200); for (size_t i = a; i < b; i++) s[i] = 'N'; } break; // N run
		case 9: for (size_t i = 0; i < L; i++) if (r() % 3 == 0) s[i] = "WSws"[r() % 4]; break; // W/S complement quirk
	}
	return s;
}

static std::vector<size_t> randomBreaks(std::mt19937_64& r, size_t L)
{
	std::vector<size_t> b;
	int k = r() % 6;
	for (int i = 0; i < k; i++)
	{
		switch (r() % 6)
		{
			case 0: b.push_back(0); break;
			case 1: b.push_back(L); break;  // GFA cannot produce this (overlap < size) but AddNode accepts it
			case 2: b.push_back(std::min(L, (size_t)(64 * (r() % 6)))); break;
			case 3: if (!b.empty()) b.push_back(b.back()); break; // duplicate
			default: b.push_back(r() % (L + 1)); break;
		}
	}
	for (auto& x : b) if (x == L && r() % 2) x = L ? L - 1 : 0;
	return b;
}

int main(int argc, char** argv)
{
	if (argc >= 2 && std::string(argv[1]) == "unit")
	{
		std::mt19937_64 r(std::stoull(argv[2]));
		int rounds = std::stoi(argv[3]);
		for (int round = 0; round < rounds; round++)
		{
			GfaGraph g;
			std::vector<std::vector<size_t>> bps;
			for (size_t L = 1; L <= 300; L++)
			{
				for (int p = 0; p < 10; p++)
				{
					g.nodes.emplace_back(pattern(r, L, p));
					g.originalNodeName.push_back(r() % 2 ? std::to_string(g.nodes.size()) : "x" + std::to_string(g.nodes.size()));
					bps.push_back(randomBreaks(r, L));
					bps.push_back(randomBreaks(r, L));
				}
			}
			for (size_t L : {1000, 2047, 2048, 2049, 4999})
			{
				for (int p = 0; p < 10; p++)
				{
					g.nodes.emplace_back(pattern(r, L, p));
					g.originalNodeName.push_back(std::to_string(g.nodes.size()));
					bps.push_back(randomBreaks(r, L));
					bps.push_back(randomBreaks(r, L));
				}
			}
			run(g, bps, false);
		}
		// all-numeric names graph (allNodeNamesAreNumbers stays true)
		{
			GfaGraph g; std::vector<std::vector<size_t>> bps;
			for (size_t L = 1; L <= 200; L++) { g.nodes.emplace_back(pattern(r, L, L % 10)); g.originalNodeName.push_back(std::to_string(L)); bps.emplace_back(); bps.emplace_back(); }
			run(g, bps, false);
		}
	}
	else if (argc >= 3 && std::string(argv[1]) == "gfa")
	{
		GfaGraph graph = GfaGraph::LoadFromFile(argv[2]);
		std::vector<std::vector<size_t>> breakpoints(graph.nodes.size() * 2);
		for (const auto& t : graph.edges)
		{
			int to = std::get<1>(t).id * 2;
			if (!std::get<1>(t).end) to += 1;
			int from = std::get<0>(t).Reverse().id * 2;
			if (!std::get<0>(t).Reverse().end) from += 1;
			breakpoints[from].push_back(std::get<2>(t));
			breakpoints[to].push_back(std::get<2>(t));
		}
		run(graph, breakpoints, true);
	}
	std::printf("REVIEW total_mismatches=%zu\n", totalMismatches);
	return totalMismatches ? 1 : 0;
}
