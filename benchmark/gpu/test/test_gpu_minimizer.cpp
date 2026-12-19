// V1 unit test for GpuMinimizer (benchmark/gpu/PLAN.md 8.4, M3).
// Reference: the upstream generator itself. upstream_minimizers.inc is extracted at build time from
// GraphAligner/src/MinimizerSeeder.cpp (charToInt .. iterateMinimizersReal, verbatim), so the expected records are
// produced by exactly the code GraphAligner runs, followed by the initMinimizers callback logic
// (threshold filter, dinode/offset value, bucket = kmer % t). The stream layout is built here independently.
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <deque>
#include <random>
#include <cstring>
#include <string>
#include <tuple>
#include <vector>

#include "upstream_minimizers.inc"
#include "GpuMinimizer.h"

namespace
{
	struct Slot { size_t start; uint32_t dinode; };
	struct Node { std::string seq; size_t threshold; std::vector<Slot> slots; };

	struct Stream
	{
		uint64_t length = 0;
		std::vector<uint64_t> seq, invalid, slotStart;
		std::vector<uint32_t> slotRank, slotDinode;
		std::vector<uint8_t> slotMinOffset;
	};

	void setBits(std::vector<uint64_t>& words, uint64_t offset, uint64_t value, unsigned bits)
	{
		for (unsigned i = 0; i < bits; i++) if ((value >> i) & 1) words[(offset + i) >> 6] |= uint64_t(1) << ((offset + i) & 63);
	}

	Stream buildStream(const std::vector<Node>& nodes)
	{
		Stream s;
		for (const auto& node : nodes) s.length += node.seq.size() + 1;
		s.seq.assign((s.length + 31) / 32 + 1, 0);
		s.invalid.assign((s.length + 63) / 64 + 1, 0);
		s.slotStart.assign((s.length + 63) / 64 + 1, 0);
		uint64_t base = 0;
		for (const auto& node : nodes)
		{
			for (size_t i = 0; i < node.seq.size(); i++)
			{
				const char c = node.seq[i];
				if (c == 'A' || c == 'C' || c == 'G' || c == 'T') setBits(s.seq, (base + i) * 2, charToInt(c), 2);
				else setBits(s.invalid, base + i, 1, 1);
			}
			setBits(s.invalid, base + node.seq.size(), 1, 1);
			for (size_t j = 0; j < node.slots.size(); j++)
			{
				const size_t start = node.slots[j].start;
				const size_t end = j + 1 < node.slots.size() ? node.slots[j + 1].start : node.seq.size();
				setBits(s.slotStart, base + start, 1, 1);
				s.slotDinode.push_back(node.slots[j].dinode);
				s.slotMinOffset.push_back(node.threshold <= start ? 0 : static_cast<uint8_t>(std::min<size_t>(node.threshold - start, 64)));
				assert(end - start <= 64 && end > start);
			}
			base += node.seq.size() + 1;
		}
		s.slotRank.assign(s.slotStart.size(), 0);
		uint64_t running = 0;
		for (size_t w = 0; w < s.slotStart.size(); w++)
		{
			s.slotRank[w] = static_cast<uint32_t>(running);
			running += __builtin_popcountll(s.slotStart[w]);
		}
		assert(running == s.slotDinode.size());
		return s;
	}

	// Expected records per bucket, in stream (= node, then position) order, from the upstream generator.
	std::vector<std::vector<uint64_t>> expected(const std::vector<Node>& nodes, unsigned k, unsigned w, size_t buckets, unsigned posWidth)
	{
		std::vector<std::vector<uint64_t>> result(buckets);
		for (const auto& node : nodes)
		{
			uint64_t lastPos = 0;
			bool first = true;
			iterateMinimizersReal(node.seq, k, w, [&](size_t pos, size_t kmer)
			{
				if (!first && pos <= lastPos) { std::printf("upstream emitted out of order / duplicate position\n"); std::abort(); }
				first = false;
				lastPos = pos;
				if (pos < node.threshold) return;
				size_t slot = 0;
				while (slot + 1 < node.slots.size() && node.slots[slot + 1].start <= pos) slot++;
				const uint64_t value = (uint64_t(node.slots[slot].dinode) << 6) | (pos - node.slots[slot].start);
				result[kmer % buckets].push_back((uint64_t(kmer) << posWidth) | value);
			});
		}
		return result;
	}

	constexpr uint64_t kGarbage = 0xA5A5A5A5A5A5A5A5ull;
	struct TestSink : GpuMinimizer::Sink
	{
		unsigned keyWidth, posWidth;
		std::vector<uint64_t> counts;
		std::vector<std::vector<uint64_t>> keys, positions;
		bool allocated = false;
		void allocate(const uint64_t* c, uint64_t** keyWords, uint64_t** posWords) override
		{
			allocated = true;
			for (size_t b = 0; b < counts.size(); b++)
			{
				counts[b] = c[b];
				// G8 (B2): data words start as garbage (the merge must write every one of them, GA_GPUMIN_DEST=assign);
				// the padding word after them starts as zero, as in sdsl::int_vector, and must stay zero.
				keys[b].assign((c[b] * keyWidth + 63) / 64 + 1, kGarbage);
				positions[b].assign((c[b] * posWidth + 63) / 64 + 1, kGarbage);
				keys[b].back() = 0;
				positions[b].back() = 0;
				keyWords[b] = keys[b].data();
				posWords[b] = positions[b].data();
			}
		}
	};

	uint64_t readBits(const std::vector<uint64_t>& words, uint64_t offset, unsigned width)
	{
		uint64_t value = 0;
		for (unsigned i = 0; i < width; i++) value |= ((words[(offset + i) >> 6] >> ((offset + i) & 63)) & 1) << i;
		return value;
	}

	std::mt19937_64 rng(20261216);

	std::string randomSequence(size_t length, const std::string& alphabet)
	{
		std::string s(length, 'A');
		for (auto& c : s) c = alphabet[rng() % alphabet.size()];
		return s;
	}

	Node makeNode(std::string seq, bool randomThreshold)
	{
		Node node;
		node.seq = std::move(seq);
		node.threshold = randomThreshold && (rng() % 2) ? rng() % (node.seq.size() + 6) : 0;
		for (size_t start = 0; start < node.seq.size();)
		{
			const size_t length = (rng() % 4 == 0) ? 1 + rng() % 64 : 64;
			node.slots.push_back(Slot { start, static_cast<uint32_t>(rng() % (uint64_t(1) << 27)) });
			start += length;
		}
		return node;
	}

	int failures = 0;

	uint64_t minRetries = 0;
	int wantKernel = -1;
	void run(const char* name, const std::vector<Node>& input, unsigned k, unsigned w, size_t buckets, const char* maxChunk)
	{
		// Record = key (2k bits) + value; for k = 16 the value must fit in 32 bits, so dinode ids are cut to 26 bits.
		const unsigned keyWidth = 2 * k, posWidth = keyWidth + 33 > 64 ? 64 - keyWidth : 33;
		std::vector<Node> nodes = input;
		for (auto& node : nodes) for (auto& slot : node.slots) slot.dinode &= static_cast<uint32_t>((uint64_t(1) << (posWidth - 6)) - 1);
		if (maxChunk) setenv("GA_GPUMIN_MAX_CHUNK_RECORDS", maxChunk, 1); else unsetenv("GA_GPUMIN_MAX_CHUNK_RECORDS");
		const Stream s = buildStream(nodes);
		const auto want = expected(nodes, k, w, buckets, posWidth);
		GpuMinimizer::StreamView view { s.length, s.slotDinode.size(), s.seq.data(), s.invalid.data(), s.slotStart.data(), s.slotRank.data(),
			s.slotDinode.data(), s.slotMinOffset.data() };
		TestSink sink;
		sink.keyWidth = keyWidth;
		sink.posWidth = posWidth;
		sink.counts.assign(buckets, 0);
		sink.keys.resize(buckets);
		sink.positions.resize(buckets);
		GpuMinimizer::Stats stats {};
		const bool onGpu = GpuMinimizer::generate(view, k, w, buckets, keyWidth, posWidth, sink, 8, stats);
		if (!onGpu)
		{
			std::printf("%-34s k=%2u w=%2u unexpected fallback reason=%s result=FAIL\n", name, k, w, stats.fallbackReason ? stats.fallbackReason : "?");
			failures++;
			return;
		}
		size_t total = 0, mismatches = 0;
		// G8 review: cases that inject faults state what must have happened (a retry, a kernel downgrade).
		if (stats.retries < minRetries) { std::printf("%s: expected >= %llu retries, got %llu\n", name, (unsigned long long)minRetries, (unsigned long long)stats.retries); mismatches++; }
		if (wantKernel >= 0 && stats.kernelVariant != wantKernel) { std::printf("%s: expected kernel %d, got %d\n", name, wantKernel, stats.kernelVariant); mismatches++; }
		for (size_t b = 0; b < buckets; b++)
		{
			total += want[b].size();
			if (sink.counts[b] != want[b].size()) { mismatches++; continue; }
			for (size_t i = 0; i < want[b].size(); i++)
			{
				const uint64_t record = (readBits(sink.keys[b], i * keyWidth, keyWidth) << posWidth) | readBits(sink.positions[b], i * posWidth, posWidth);
				if (record != want[b][i]) { mismatches++; break; }
			}
			// Bits after the last record (rest of the last data word, padding word) must be zero, as upstream writes them.
			auto tailClean = [](const std::vector<uint64_t>& words, uint64_t bits)
			{
				for (uint64_t bit = bits; bit < words.size() * 64; bit++) if ((words[bit >> 6] >> (bit & 63)) & 1) return false;
				return true;
			};
			if (!tailClean(sink.keys[b], want[b].size() * keyWidth) || !tailClean(sink.positions[b], want[b].size() * posWidth)) mismatches++;
		}
		std::printf("%-34s k=%2u w=%2u buckets=%3zu positions=%10llu records=%9zu chunks=%4llu retries=%llu busy_ms=%.2f result=%s\n", name, k, w, buckets,
			(unsigned long long)s.length, total, (unsigned long long)stats.chunks, (unsigned long long)stats.retries, stats.gpuBusyMs, mismatches == 0 ? "OK" : "FAIL");
		if (mismatches != 0) failures++;
	}

	// G8 (A5): unsupported parameters / no device memory must return false without touching the sink.
	void expectFallback(const char* name, const std::vector<Node>& nodes, unsigned k, unsigned w, size_t buckets, unsigned keyWidth, unsigned posWidth,
		const char* reason)
	{
		const Stream s = buildStream(nodes);
		GpuMinimizer::StreamView view { s.length, s.slotDinode.size(), s.seq.data(), s.invalid.data(), s.slotStart.data(), s.slotRank.data(),
			s.slotDinode.data(), s.slotMinOffset.data() };
		TestSink sink;
		sink.keyWidth = keyWidth;
		sink.posWidth = posWidth;
		sink.counts.assign(std::max<size_t>(buckets, 1), 0);
		sink.keys.resize(std::max<size_t>(buckets, 1));
		sink.positions.resize(std::max<size_t>(buckets, 1));
		GpuMinimizer::Stats stats {};
		const bool onGpu = GpuMinimizer::generate(view, k, w, buckets, keyWidth, posWidth, sink, 8, stats);
		const bool ok = !onGpu && !sink.allocated && stats.fallbackReason != nullptr && std::string(stats.fallbackReason) == reason;
		std::printf("%-34s k=%2u w=%2u buckets=%3zu fallback=%s result=%s\n", name, k, w, buckets, stats.fallbackReason ? stats.fallbackReason : "none", ok ? "OK" : "FAIL");
		if (!ok) failures++;
	}
}

int main(int argc, char** argv)
{
	setvbuf(stdout, nullptr, _IONBF, 0);
	const bool quick = argc > 1 && std::string(argv[1]) == "--quick";
	std::vector<Node> uniform, lowEntropy, ambiguous, shortNodes, longNode, mixed;
	for (int i = 0; i < 3000; i++) uniform.push_back(makeNode(randomSequence(rng() % 400, "ACGT"), true));
	for (int i = 0; i < 1500; i++)
	{
		const int type = i % 5;
		std::string s;
		if (type == 0) s = std::string(rng() % 300, "ACGT"[rng() % 4]);
		else if (type == 1) { for (size_t j = 0, n = rng() % 300; j < n; j++) s += "AC"[j % 2]; }
		else if (type == 2) s = randomSequence(rng() % 300, "AC");
		else if (type == 3) { for (size_t j = 0, n = rng() % 300; j < n; j++) s += "ACG"[j % 3]; }
		else s = randomSequence(rng() % 300, "AAAAAAAC");
		lowEntropy.push_back(makeNode(s, true));
	}
	for (int i = 0; i < 2000; i++)
	{
		std::string s = randomSequence(rng() % 400, "ACGT");
		for (auto& c : s) if (rng() % 30 == 0) c = (rng() % 2) ? 'N' : 'R';
		if (s.size() > 50 && rng() % 3 == 0) for (size_t j = 10, n = 10 + rng() % 30; j < n; j++) s[j] = 'N';
		ambiguous.push_back(makeNode(s, true));
	}
	for (int i = 0; i < 3000; i++) shortNodes.push_back(makeNode(randomSequence(rng() % 26, i % 3 == 0 ? "AC" : "ACGT"), true));
	longNode.push_back(makeNode(randomSequence(200000, "ACGT") + std::string(5000, 'A') + randomSequence(3000, "ACGT"), true));

	run("uniform", uniform, 15, 20, 20, nullptr);
	run("uniform multi-chunk", uniform, 15, 20, 20, "1024");
	run("low entropy (ties)", lowEntropy, 15, 20, 20, nullptr);
	run("low entropy multi-chunk", lowEntropy, 15, 20, 7, "2048");
	run("ambiguous N/R", ambiguous, 15, 20, 20, nullptr);
	run("short nodes (< W, = W)", shortNodes, 15, 20, 20, nullptr);
	run("long node", longNode, 15, 20, 20, "5000");
	run("one bucket", uniform, 15, 20, 1, nullptr);
	run("256 buckets", ambiguous, 15, 20, 256, nullptr);
	run("k=16 w=32", ambiguous, 16, 32, 20, nullptr);
	run("k=11 w=11 (window of one k-mer)", lowEntropy, 11, 11, 13, nullptr);
	run("k=5 w=9", ambiguous, 5, 9, 3, nullptr);
	run("k=12 w=30", lowEntropy, 12, 30, 20, "3000");
	// G8: both chunk pipelines (overlap is the default) on multi-chunk inputs.
	setenv("GA_GPUMIN_PIPELINE", "sync", 1);
	run("sync: uniform multi-chunk", uniform, 15, 20, 20, "1024");
	run("sync: low entropy multi-chunk", lowEntropy, 15, 20, 7, "2048");
	run("sync: ambiguous", ambiguous, 15, 20, 20, nullptr);
	unsetenv("GA_GPUMIN_PIPELINE");
	// G8 (A5): unsupported parameters return false, the sink is never called.
	expectFallback("fallback w < k", uniform, 15, 14, 20, 30, 33, "unsupported_parameters");
	expectFallback("fallback k = 0", uniform, 0, 20, 20, 30, 33, "unsupported_parameters");
	expectFallback("fallback k = 17", uniform, 17, 20, 20, 34, 30, "unsupported_parameters");
	expectFallback("fallback w = 33", uniform, 15, 33, 20, 30, 33, "unsupported_parameters");
	expectFallback("fallback 257 buckets", uniform, 15, 20, 257, 30, 33, "unsupported_parameters");
	expectFallback("fallback 0 buckets", uniform, 15, 20, 0, 30, 33, "unsupported_parameters");
	expectFallback("fallback widths > 64", uniform, 15, 20, 20, 30, 35, "unsupported_parameters");
	expectFallback("fallback key width < 2k", uniform, 15, 20, 20, 29, 33, "unsupported_parameters");
	expectFallback("fallback empty stream", std::vector<Node>(), 15, 20, 20, 30, 33, "empty_stream");
	// G8 (B3): simulated out-of-memory (test hook). 8 resident allocations precede the chunk buffers, 9 with the
	// candidate bitmap of the bitmap kernel (the default); the 9th failing then switches to the striped kernel.
	const char* kernelEnv = std::getenv("GA_GPUMIN_KERNEL");
	const bool bitmapKernel = kernelEnv == nullptr || std::strcmp(kernelEnv, "bitmap") == 0;
	const std::string chunkSkip = bitmapKernel ? "9" : "8";
	setenv("GA_GPUMIN_FAULT_OOM", "0:1", 1);
	expectFallback("OOM on the resident stream", uniform, 15, 20, 20, 30, 33, "device_memory_stream");
	if (bitmapKernel)
	{
		setenv("GA_GPUMIN_FAULT_OOM", "8:1", 1);
		wantKernel = 1;
		run("OOM on the bitmap: striped kernel", uniform, 15, 20, 20, nullptr);
		wantKernel = -1;
	}
	minRetries = 1;
	setenv("GA_GPUMIN_FAULT_OOM", (chunkSkip + ":1").c_str(), 1);
	run("OOM once on chunk buffers: retry", uniform, 15, 20, 20, nullptr);
	setenv("GA_GPUMIN_FAULT_OOM", (chunkSkip + ":3").c_str(), 1);
	run("OOM 3x on chunk buffers: retry", lowEntropy, 15, 20, 20, nullptr);
	minRetries = 0;
	setenv("GA_GPUMIN_FAULT_OOM", (chunkSkip + ":100000").c_str(), 1);
	expectFallback("OOM always on chunk buffers", uniform, 15, 20, 20, 30, 33, "device_memory_chunks");
	unsetenv("GA_GPUMIN_FAULT_OOM");
	if (!quick)
	{
		for (int i = 0; i < 60000; i++)
		{
			const int type = i % 10;
			std::string s = type < 7 ? randomSequence(rng() % 700, "ACGT") : type == 7 ? randomSequence(rng() % 700, "AC") : std::string(rng() % 400, 'A');
			if (type == 9) for (auto& c : s) if (rng() % 50 == 0) c = 'N';
			mixed.push_back(makeNode(s, true));
		}
		run("mixed 21M positions", mixed, 15, 20, 20, nullptr);
		run("mixed 21M positions multi-chunk", mixed, 15, 20, 8, "100000");
	}
	std::printf("%s (%d failures)\n", failures == 0 ? "PASSED" : "FAILED", failures);
	return failures == 0 ? 0 : 1;
}
