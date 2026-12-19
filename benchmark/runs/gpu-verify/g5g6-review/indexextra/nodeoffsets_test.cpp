// Independent reviewer test (G6a): upstream GfaGraph + DirectedGraph::BuildFromGFA (unmodified upstream objects),
// then the upstream node-offset loop (re-typed here from MinimizerSeeder.cpp, not taken from GaIndexExtra.h)
// vs GaIndexExtra::nodeOffsets from the header under test, for several thread counts.
#include <cstdio>
#include <string>
#include <unordered_map>
#include "GfaGraph.h"
#include "BigraphToDigraph.h"
#include "AlignmentGraph.h"
#include INDEXEXTRA_HEADER

static std::unordered_map<size_t, size_t> reference(const AlignmentGraph& graph)
{
	// MinimizerSeeder::initMinimizers, upstream commit 3c048f2
	std::unordered_map<size_t, size_t> nodeMinimizerStart;
	for (size_t i = 0; i < graph.NodeSize(); i++)
	{
		nodeMinimizerStart[graph.BigraphNodeID(i)] = std::max(nodeMinimizerStart[graph.BigraphNodeID(i)], (size_t)0);
		bool skipStart = false;
		for (auto n : graph.InNeighbors(i))
		{
			if (graph.BigraphNodeID(n) != graph.BigraphNodeID(i))
			{
				skipStart = true;
				break;
			}
		}
		if (skipStart)
		{
			nodeMinimizerStart[graph.BigraphNodeID(i)] = std::max(nodeMinimizerStart[graph.BigraphNodeID(i)], graph.NodeOffset(i));
		}
	}
	return nodeMinimizerStart;
}

int main(int argc, char** argv)
{
	unsetenv("GA_INDEXEXTRA_VERIFY");
	auto gfa = GfaGraph::LoadFromFile(argv[1]);
	AlignmentGraph graph = DirectedGraph::BuildFromGFA(gfa);
	const auto ref = reference(graph);
	size_t nonzero = 0, multiEntry = 0;
	for (auto& p : ref) nonzero += p.second != 0;
	// bigraph nodes with >= 2 distinct in-entry offsets (where the max actually matters)
	std::unordered_map<size_t, size_t> entries;
	for (size_t i = 0; i < graph.NodeSize(); i++)
	{
		bool other = false;
		for (auto n : graph.InNeighbors(i)) if (graph.BigraphNodeID(n) != graph.BigraphNodeID(i)) { other = true; break; }
		if (other && graph.NodeOffset(i) > 0) entries[graph.BigraphNodeID(i)]++;
	}
	for (auto& p : entries) multiEntry += p.second >= 2;
	bool allOk = true;
	for (size_t t : { (size_t)1, (size_t)2, (size_t)3, (size_t)8, (size_t)20, (size_t)64 })
	{
		std::unordered_map<size_t, size_t> fast;
		GaIndexExtra::nodeOffsets(graph, t, fast);
		const bool ok = fast == ref;
		allOk = allOk && ok;
		size_t diff = 0;
		for (auto& p : ref) { auto f = fast.find(p.first); if (f == fast.end() || f->second != p.second) diff++; }
		printf("NODEOFFSETS threads=%zu result=%s keys=%zu ref_keys=%zu nonzero=%zu multi_entry_nodes=%zu differing=%zu dinodes=%zu\n",
			t, ok ? "OK" : "FAIL", fast.size(), ref.size(), nonzero, multiEntry, diff, graph.NodeSize());
	}
	return allOk ? 0 : 1;
}
