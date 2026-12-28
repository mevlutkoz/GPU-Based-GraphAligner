// How well does a group of W threads fill up if, whenever the next node has no valid result, it computes that node and the first
// W-1 heap entries without a valid result? A result is valid while no edge was added to the node (edges are append-only) since.
// Counts only, replayed on recorded slices (profile/instrument_d4trace.py). Usage: lookahead_dp_queue <trace.bin>
#include "GaDpQueue.h"
#include <cstdio>
#include <fstream>
#include <vector>
using namespace gadp;
struct Op { uint32_t node, component; int32_t score; };

int main(int, char** argv)
{
	std::ifstream f(argv[1], std::ios::binary);
	std::vector<std::vector<Op>> slices;
	uint32_t n;
	while (f.read((char*)&n, 4)) { slices.emplace_back(n); f.read((char*)slices.back().data(), n * sizeof(Op)); if (!f) return 1; }
	const uint32_t cap = 1 << 15, tableSize = 1 << 16;
	std::vector<uint64_t> order(cap), table(tableSize); std::vector<uint32_t> hs(cap), node(cap), count(cap), valid(cap);
	for (uint32_t W : { 1u, 8u, 16u, 32u, 64u, 128u }) for (uint32_t scan : { W, 4 * W })
	{
		unsigned long long pops = 0, calcs = 0, batches = 0, maxBatches = 0;
		std::fill(table.begin(), table.end(), 0);
		uint32_t stamp = 0;
		for (const auto& ops : slices)
		{
			Queue<1> q { order.data(), hs.data(), table.data(), node.data(), count.data(), tableSize - 1, cap, cap };
			q.begin(++stamp);
			unsigned long long mine = 0;
			for (const Op& op : ops)
			{
				if (!(op.node >> 31))
				{
					uint32_t edge = 0; const uint32_t s = q.insert(op.node, op.component, op.score, edge);
					if (q.failed) return 1;
					valid[s] = 0; // new edge: any earlier result is stale
					continue;
				}
				if (q.topNode() != (op.node & 0x7fffffff)) { printf("order differs\n"); return 1; }
				if (!valid[hs[0]])
				{
					mine++;
					uint32_t taken = 0;
					for (uint32_t h = 0; h < q.size && h < scan && taken < W; h++) if (!valid[hs[h]]) { valid[hs[h]] = 1; taken++; }
					calcs += taken;
				}
				valid[hs[0]] = 0;
				q.pop();
				pops++;
			}
			batches += mine;
			if (mine > maxBatches) maxBatches = mine;
		}
		printf("W %3u scan %3u | pops %llu | calculations/pop %.3f | pops per batch %.2f | average fill %.2f | batches per slice %.1f (max %llu)\n",
			W, scan, pops, (double)calcs / pops, (double)pops / batches, (double)calcs / batches, (double)batches / slices.size(), maxBatches);
	}
}
