#pragma once
// G9 (D4): the ordered node queue of ComponentPriorityQueue for one lane, host and device. The heap repeats libstdc++'s
// std::push_heap / std::pop_heap step by step, because ties are resolved by the position inside the heap.
// Stride > 1 interleaves the arrays of Stride lanes (one warp) for coalesced access.
#include <cstddef>
#include "GaDpNode.h"

namespace gadp {

template <uint32_t Stride>
struct Queue {
	// capacities: heap[heapCapacity], keys/stamps/slots[tableSize] (power of two), nodes/active[slotCapacity]
	uint64_t* order;   // component << 32 | (score ^ sign bit): one compare instead of two
	uint32_t* heapSlot;
	uint64_t* table;   // stamp << 32 | slot
	uint32_t* node;
	uint32_t* count;   // waiting edges of the slot; 0 = not in the heap
	uint32_t tableMask, slotCapacity, heapCapacity, stamp, used, size;
	bool failed;

	static GA_HD uint64_t key(uint32_t component, int32_t score) { return (uint64_t)component << 32 | ((uint32_t)score ^ 0x80000000u); }
	GA_HD void begin(uint32_t newStamp) { stamp = newStamp; used = size = 0; failed = false; }

	GA_HD uint32_t slotOf(uint32_t n)
	{
		uint32_t at = (uint32_t)((n * 0x9e3779b97f4a7c15ULL) >> 40) & tableMask;
		for (;; at = (at + 1) & tableMask)
		{
			const uint64_t e = table[(size_t)at * Stride];
			if ((uint32_t)(e >> 32) != stamp) break;
			if (node[(size_t)(uint32_t)e * Stride] == n) return (uint32_t)e;
		}
		if (used == slotCapacity) { failed = true; return 0; }
		table[(size_t)at * Stride] = (uint64_t)stamp << 32 | used;
		node[(size_t)used * Stride] = n;
		count[(size_t)used * Stride] = 0;
		return used++;
	}

	GA_HD void siftUp(uint32_t hole, uint64_t k, uint32_t s)
	{
		while (hole > 0)
		{
			const uint32_t parent = (hole - 1) / 2;
			const uint64_t p = order[(size_t)parent * Stride];
			if (!(p > k)) break;
			order[(size_t)hole * Stride] = p;
			heapSlot[(size_t)hole * Stride] = heapSlot[(size_t)parent * Stride];
			hole = parent;
		}
		order[(size_t)hole * Stride] = k;
		heapSlot[(size_t)hole * Stride] = s;
	}

	// Returns the slot and the index of the new edge among the node's waiting edges.
	GA_HD uint32_t insert(uint32_t n, uint32_t component, int32_t score, uint32_t& edge)
	{
		const uint32_t s = slotOf(n);
		if (failed) return 0;
		edge = count[(size_t)s * Stride]++;
		if (edge == 0)
		{
			if (size == heapCapacity) { failed = true; return 0; }
			siftUp(size++, key(component, score), s);
		}
		return s;
	}

	GA_HD uint32_t topNode() const { return node[(size_t)heapSlot[0] * Stride]; }

	GA_HD void pop()
	{
		count[(size_t)heapSlot[0] * Stride] = 0;
		const uint32_t n = --size;
		if (n == 0) return;
		const uint64_t k = order[(size_t)n * Stride];
		const uint32_t s = heapSlot[(size_t)n * Stride];
		// std::__adjust_heap: move the hole to the bottom, then push the value up
		uint32_t hole = 0, child = 0;
		while (child < (n - 1) / 2 && n > 1)
		{
			child = 2 * (child + 1);
			uint64_t right = order[(size_t)child * Stride];
			const uint64_t left = order[(size_t)(child - 1) * Stride];
			if (right > left) { child--; right = left; }
			order[(size_t)hole * Stride] = right;
			heapSlot[(size_t)hole * Stride] = heapSlot[(size_t)child * Stride];
			hole = child;
		}
		if ((n & 1) == 0 && child == (n - 2) / 2)
		{
			child = 2 * (child + 1);
			order[(size_t)hole * Stride] = order[(size_t)(child - 1) * Stride];
			heapSlot[(size_t)hole * Stride] = heapSlot[(size_t)(child - 1) * Stride];
			hole = child - 1;
		}
		siftUp(hole, k, s);
	}
};
}
