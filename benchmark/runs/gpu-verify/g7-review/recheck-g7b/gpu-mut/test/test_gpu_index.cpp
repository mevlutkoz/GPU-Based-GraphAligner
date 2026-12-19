// Unit test for GpuIndex::processBucket against the upstream MinimizerSeeder algorithm and BooPHF.h.
// Builds random buckets (edge cases included), packs them like sdsl::int_vector<0>, and compares
// the GPU output (full pipeline, grouping pipeline, multi-batch) element by element and the
// serialised mphf byte by byte. Meant to run under compute-sanitizer as well.
#include "GpuIndex.h"
#include "BooPHF.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <random>
#include <sstream>
#include <string>
#include <vector>

typedef boomphf::mphf<uint64_t, boomphf::SingleHashFunctor<uint64_t>> Locator;

static int failures = 0;
#define EXPECT(cond, ...) do { if (!(cond)) { std::printf("  FAIL: " __VA_ARGS__); std::printf("\n"); failures++; return false; } } while (0)

struct Packed
{
	unsigned width = 0;
	size_t size = 0;
	std::vector<uint64_t> words;
	void init(unsigned w, size_t n) { width = w; size = n; words.assign((n * w + 63) / 64 + 1, 0); }
	void set(size_t i, uint64_t v)
	{
		const uint64_t bit = i * width;
		const uint64_t mask = width == 64 ? ~0ULL : ((1ULL << width) - 1);
		v &= mask;
		const size_t wi = bit >> 6;
		const unsigned bi = bit & 63;
		words[wi] &= ~(mask << bi);
		words[wi] |= v << bi;
		if (bi + width > 64)
		{
			const unsigned spill = bi + width - 64;
			words[wi + 1] &= ~((1ULL << spill) - 1);
			words[wi + 1] |= v >> (64 - bi);
		}
	}
	uint64_t get(size_t i) const
	{
		const uint64_t bit = i * width;
		const size_t wi = bit >> 6;
		const unsigned bi = bit & 63;
		uint64_t v = words[wi] >> bi;
		if (bi + width > 64) v |= words[wi + 1] << (64 - bi);
		return width == 64 ? v : (v & ((1ULL << width) - 1));
	}
};

struct Sink : GpuIndex::Sink
{
	Packed startPos, kmerCheck;
	unsigned startWidth, kmerWidth;
	std::string bytes;
	void allocate(size_t unique, uint64_t** s, uint64_t** k) override
	{
		startPos.init(startWidth, unique + 1);
		kmerCheck.init(kmerWidth, unique);
		*s = startPos.words.data();
		*k = kmerCheck.words.data();
	}
	void locator(const char* b, size_t size) override { bytes.assign(b, size); }
};

static std::string save(const Locator& locator)
{
	std::ostringstream stream;
	locator.save(stream);
	return stream.str();
}

static bool runCase(const char* name, const std::vector<uint32_t>& keys, const std::vector<uint64_t>& values, unsigned keyWidth, unsigned posWidth,
	const char* pipeline, const char* maxRecords)
{
	const size_t n = keys.size();
	if (pipeline) setenv("GA_GPU_PIPELINE", pipeline, 1); else unsetenv("GA_GPU_PIPELINE");
	if (maxRecords) setenv("GA_GPU_MAX_RECORDS", maxRecords, 1); else unsetenv("GA_GPU_MAX_RECORDS");
	Packed keyPacked, posPacked, positions;
	keyPacked.init(keyWidth, n);
	posPacked.init(posWidth, n);
	positions.init(posWidth, n);
	for (size_t i = 0; i < n; i++) { keyPacked.set(i, keys[i]); posPacked.set(i, values[i]); }
	const unsigned startWidth = static_cast<uint8_t>(log2(n) + 1); // sdsl width(uint8_t) of log2(n)+1
	Sink sink;
	sink.startWidth = startWidth;
	sink.kmerWidth = keyWidth;
	std::vector<uint64_t> sortedPos(n);
	std::vector<uint32_t> uniqueKeys(n), counts(n);
	GpuIndex::Stats stats{};
	GpuIndex::Result result = GpuIndex::processBucket(keyPacked.words.data(), keyWidth, posPacked.words.data(), posWidth, n, startWidth,
		positions.words.data(), sink, sortedPos.data(), uniqueKeys.data(), counts.data(), stats);

	// Upstream reference.
	std::vector<uint64_t> referenceKeys(keys.begin(), keys.end());
	std::sort(referenceKeys.begin(), referenceKeys.end());
	referenceKeys.erase(std::unique(referenceKeys.begin(), referenceKeys.end()), referenceKeys.end());
	Locator reference(referenceKeys.size(), referenceKeys, 1, 2, true, false);
	const size_t u = referenceKeys.size();
	std::vector<uint64_t> startPos(u + 1, 0), kmerCheck(u, 0), refPositions(n, 0);
	for (size_t i = 0; i < n; i++) { size_t m = reference.lookup(keys[i]); startPos[m] += 1; kmerCheck[m] = keys[i]; }
	for (size_t i = 1; i < startPos.size(); i++) startPos[i] += startPos[i - 1];
	for (size_t i = 0; i < n; i++) { size_t m = reference.lookup(keys[i]); startPos[m] -= 1; refPositions[startPos[m]] = values[i]; }

	std::printf("%-34s n=%-9zu u=%-9zu full=%d batches=%zu final_hash=%zu ", name, n, u, int(result.full), stats.batches, stats.finalHashKeys);
	EXPECT(result.unique == u, "unique %zu != %zu", result.unique, u);
	if (result.full)
	{
		const std::string expected = save(reference);
		EXPECT(stats.finalHashKeys > 1 || expected == sink.bytes, "locator bytes differ (sizes %zu %zu)", expected.size(), sink.bytes.size());
		Locator loaded;
		std::istringstream stream(sink.bytes);
		loaded.load(stream);
		for (size_t j = 0; j < u; j++) EXPECT(loaded.lookup(referenceKeys[j]) == reference.lookup(referenceKeys[j]), "lookup %zu", j);
		for (size_t i = 0; i <= u; i++) EXPECT(sink.startPos.get(i) == startPos[i], "startPos[%zu] %llu != %llu", i, (unsigned long long)sink.startPos.get(i), (unsigned long long)startPos[i]);
		for (size_t i = 0; i < u; i++) EXPECT(sink.kmerCheck.get(i) == kmerCheck[i], "kmerCheck[%zu]", i);
		for (size_t i = 0; i < n; i++) EXPECT(positions.get(i) == refPositions[i], "positions[%zu]", i);
		// Bits past the last element must be zero (sdsl leaves them zero).
		const size_t usedBits = n * posWidth;
		if (usedBits % 64) EXPECT((positions.words[usedBits / 64] >> (usedBits % 64)) == 0, "dirty tail bits");
	}
	else
	{
		// Grouping only: stable order, sorted distinct keys, counts.
		std::vector<size_t> order(n);
		for (size_t i = 0; i < n; i++) order[i] = i;
		std::stable_sort(order.begin(), order.end(), [&](size_t a, size_t b) { return keys[a] < keys[b]; });
		for (size_t i = 0; i < n; i++) EXPECT(sortedPos[i] == values[order[i]], "sortedPos[%zu]", i);
		size_t g = 0;
		for (size_t j = 0; j < u; j++)
		{
			EXPECT(uniqueKeys[j] == referenceKeys[j], "uniqueKeys[%zu]", j);
			size_t c = 0;
			while (g < n && keys[order[g]] == referenceKeys[j]) { g++; c++; }
			EXPECT(counts[j] == c, "counts[%zu]", j);
		}
	}
	std::printf("OK\n");
	return true;
}

int main(int argc, char** argv)
{
	std::setvbuf(stdout, nullptr, _IONBF, 0);
	const bool quick = argc > 1 && std::strcmp(argv[1], "--quick") == 0;
	GpuIndex::init(std::getenv("TEST_EXPECTED") ? std::strtoull(std::getenv("TEST_EXPECTED"), nullptr, 10) : 0); // 0: no expected-bucket count, the block cache is never flushed by the test
	std::mt19937_64 random(20261216);
	auto make = [&](size_t n, size_t distinct, unsigned keyWidth, unsigned posWidth, std::vector<uint32_t>& keys, std::vector<uint64_t>& values, bool skewed)
	{
		keys.resize(n);
		values.resize(n);
		const uint64_t keyMask = (keyWidth == 32) ? 0xFFFFFFFFULL : ((1ULL << keyWidth) - 1);
		std::vector<uint32_t> pool;
		{
			std::vector<uint32_t> drawn;
			while (pool.size() < distinct)
			{
				drawn.clear();
				for (size_t i = pool.size(); i < distinct; i++) drawn.push_back(static_cast<uint32_t>(random() & keyMask));
				pool.insert(pool.end(), drawn.begin(), drawn.end());
				std::sort(pool.begin(), pool.end());
				pool.erase(std::unique(pool.begin(), pool.end()), pool.end());
			}
			std::shuffle(pool.begin(), pool.end(), random);
		}
		const bool allDistinct = distinct == n && !skewed;
		for (size_t i = 0; i < n; i++)
		{
			size_t pick = allDistinct ? i : skewed ? std::min<size_t>(distinct - 1, size_t(std::pow(double(random() % 1000000) / 1e6, 4) * distinct)) : random() % distinct;
			keys[i] = pool[pick];
			values[i] = posWidth == 64 ? random() : (random() & ((1ULL << posWidth) - 1));
		}
	};
	std::vector<uint32_t> keys;
	std::vector<uint64_t> values;
	struct Spec { const char* name; size_t n; size_t distinct; unsigned kw; unsigned pw; bool skewed; };
	std::vector<Spec> specs = {
		{"single record", 1, 1, 30, 33, false},
		{"two records same key", 2, 1, 30, 33, false},
		{"all distinct (u = n)", 1000, 1000000000, 30, 33, false},
		{"one key repeated", 5000, 1, 30, 33, false},
		{"small mixed", 939, 760, 30, 27, false},
		{"width 64 positions", 20000, 5000, 30, 64, false},
		{"width 32 keys", 20000, 5000, 32, 40, false},
		{"skewed groups", 300000, 40000, 30, 33, true},
		{"medium uniform", 1000000, 130000, 30, 33, false},
	};
	if (!quick) specs.push_back({"large (> one upload chunk)", 40000000, 5300000, 30, 33, true});
	for (const Spec& spec : specs)
	{
		make(spec.n, std::min(spec.distinct, spec.n), spec.kw, spec.pw, keys, values, spec.skewed);
		std::string base(spec.name);
		runCase((base + " [full]").c_str(), keys, values, spec.kw, spec.pw, nullptr, nullptr);
		runCase((base + " [group]").c_str(), keys, values, spec.kw, spec.pw, "group", nullptr);
		if (spec.n >= 1000)
		{
			// A key group cannot be split across batches: capacity must be at least the largest 16-bit key bin.
			std::map<uint32_t, size_t> bins;
			for (uint32_t k : keys) bins[k >> (spec.kw > 16 ? spec.kw - 16 : 0)]++;
			size_t largest = 0;
			for (auto& bin : bins) largest = std::max(largest, bin.second);
			const size_t capacity = std::max(spec.n / 7 + 1, largest);
			if (capacity < spec.n) runCase((base + " [multi-batch]").c_str(), keys, values, spec.kw, spec.pw, nullptr, std::to_string(capacity).c_str());
		}
	}
	std::printf("%s: %d failure(s)\n", failures ? "FAILED" : "PASSED", failures);
	return failures ? 1 : 0;
}
