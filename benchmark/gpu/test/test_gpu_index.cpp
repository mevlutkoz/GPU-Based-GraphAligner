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
#include <atomic>
#include <map>
#include <random>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

typedef boomphf::mphf<uint64_t, boomphf::SingleHashFunctor<uint64_t>> Locator;

static std::atomic<int> failures{0}; // incremented by the concurrent stress threads too

// Expected path of a case (G8 post-review): the test checks the path it asked for, not the path that came back.
// -1 = not checked. maxBatches -1 = no upper bound.
struct Expect { int full; long minBatches; long maxBatches; int retries; };
static const Expect kFull{1, 1, 1, 0}, kGroup{0, 1, 1, 0}, kMultiBatch{0, 2, -1, 0}, kEmpty{0, 0, 0, 0};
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
	const char* pipeline, const char* maxRecords, const Expect& expect)
{
	const size_t n = keys.size();
	// Test of the test: TEST_FORCE_PIPELINE=group sends every case down the grouping path; the [full] expectations must fail.
	if (const char* force = std::getenv("TEST_FORCE_PIPELINE")) pipeline = force;
	if (pipeline) setenv("GA_GPU_PIPELINE", pipeline, 1); else unsetenv("GA_GPU_PIPELINE");
	if (maxRecords) setenv("GA_GPU_MAX_RECORDS", maxRecords, 1); else unsetenv("GA_GPU_MAX_RECORDS");
	Packed keyPacked, posPacked, positions;
	keyPacked.init(keyWidth, n);
	posPacked.init(posWidth, n);
	positions.init(posWidth, n);
	for (size_t i = 0; i < n; i++) { keyPacked.set(i, keys[i]); posPacked.set(i, values[i]); }
	const unsigned startWidth = n == 0 ? 64 : static_cast<uint8_t>(log2(n) + 1); // sdsl width(uint8_t) of log2(n)+1 (64 for n = 0)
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

	std::printf("%-34s n=%-9zu u=%-9zu full=%d batches=%zu final_hash=%zu hits=%llu misses=%llu ", name, n, u, int(result.full), stats.batches, stats.finalHashKeys,
		(unsigned long long)stats.bucketCacheHits, (unsigned long long)stats.bucketCacheMisses);
	EXPECT(!result.fallback, "unexpected fallback (%s)", result.fallbackReason ? result.fallbackReason : "?");
	EXPECT(result.unique == u, "unique %zu != %zu", result.unique, u);
	EXPECT(expect.full < 0 || int(result.full) == expect.full, "path full=%d, expected %d", int(result.full), expect.full);
	EXPECT(expect.minBatches < 0 || long(stats.batches) >= expect.minBatches, "batches %zu < expected %ld", stats.batches, expect.minBatches);
	EXPECT(expect.maxBatches < 0 || long(stats.batches) <= expect.maxBatches, "batches %zu > expected %ld", stats.batches, expect.maxBatches);
	EXPECT(expect.retries < 0 || stats.retries == expect.retries, "retries %d, expected %d", stats.retries, expect.retries);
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
	GpuIndex::init();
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
		runCase((base + " [full]").c_str(), keys, values, spec.kw, spec.pw, nullptr, nullptr, kFull);
		runCase((base + " [group]").c_str(), keys, values, spec.kw, spec.pw, "group", nullptr, kGroup);
		if (spec.n >= 1000)
		{
			// A key group cannot be split across batches: capacity must be at least the largest 16-bit key bin.
			std::map<uint32_t, size_t> bins;
			for (uint32_t k : keys) bins[k >> (spec.kw > 16 ? spec.kw - 16 : 0)]++;
			size_t largest = 0;
			for (auto& bin : bins) largest = std::max(largest, bin.second);
			const size_t capacity = std::max(spec.n / 7 + 1, largest);
			if (capacity < spec.n) runCase((base + " [multi-batch]").c_str(), keys, values, spec.kw, spec.pw, nullptr, std::to_string(capacity).c_str(), kMultiBatch);
		}
	}
	// ---------------------------------------------------------------- G8 boundary, fallback, lifetime and concurrency
	// Sizes around powers of two: the start-position width log2(n)+1 changes at n = 2^k (G8 post-review).
	for (size_t n : {size_t(3), size_t(4), size_t(5), size_t(7), size_t(8), size_t(9), size_t(1023), size_t(1024), size_t(1025),
		size_t(65535), size_t(65536), size_t(65537)})
	{
		make(n, std::max<size_t>(1, n / 3), 30, 33, keys, values, false);
		runCase(("pow2 boundary n=" + std::to_string(n) + " [full]").c_str(), keys, values, 30, 33, nullptr, nullptr, kFull);
		runCase(("pow2 boundary n=" + std::to_string(n) + " [group]").c_str(), keys, values, 30, 33, "group", nullptr, kGroup);
	}
	{
		// Identical positions under different and equal keys: the stable order of equal keys must still be kept.
		make(10000, 700, 30, 33, keys, values, true);
		for (auto& v : values) v = 12345;
		runCase("identical positions [full]", keys, values, 30, 33, nullptr, nullptr, kFull);
		runCase("identical positions [group]", keys, values, 30, 33, "group", nullptr, kGroup);
	}
	{
		// Empty bucket: nothing to do, no fallback, no device work.
		std::vector<uint32_t> none;
		std::vector<uint64_t> noValues;
		runCase("empty bucket (n = 0)", none, noValues, 30, 33, nullptr, nullptr, kEmpty);
	}
	{
		// Unsupported shapes must come back as a fallback, never abort.
		std::printf("%-34s ", "unsupported key width 33");
		std::vector<uint64_t> words(4, 0);
		Sink sink;
		sink.startWidth = 2;
		sink.kmerWidth = 33;
		std::vector<uint64_t> sortedPos(2), positions(4);
		std::vector<uint32_t> uniqueKeys(2), counts(2);
		GpuIndex::Stats stats{};
		GpuIndex::Result r = GpuIndex::processBucket(words.data(), 33, words.data(), 20, 2, 2, positions.data(), sink, sortedPos.data(), uniqueKeys.data(), counts.data(), stats);
		if (!r.fallback || std::strcmp(r.fallbackReason, "unsupported_input") != 0) { std::printf("  FAIL: no fallback\n"); failures++; }
		else std::printf("fallback=%s OK\n", r.fallbackReason);
		std::printf("%-34s ", "unsupported position width 0");
		r = GpuIndex::processBucket(words.data(), 30, words.data(), 0, 2, 2, positions.data(), sink, sortedPos.data(), uniqueKeys.data(), counts.data(), stats);
		if (!r.fallback) { std::printf("  FAIL: no fallback\n"); failures++; } else std::printf("fallback=%s OK\n", r.fallbackReason);
	}
	{
		// A 16-bit key bin larger than the (forced) capacity: before G8 an abort, now a CPU fallback.
		make(50000, 1, 30, 33, keys, values, false);
		Packed keyPacked, posPacked, positions;
		keyPacked.init(30, keys.size()); posPacked.init(33, keys.size()); positions.init(33, keys.size());
		for (size_t i = 0; i < keys.size(); i++) { keyPacked.set(i, keys[i]); posPacked.set(i, values[i]); }
		setenv("GA_GPU_MAX_RECORDS", "1000", 1);
		Sink sink; sink.startWidth = 16; sink.kmerWidth = 30;
		std::vector<uint64_t> sortedPos(keys.size()); std::vector<uint32_t> uniqueKeys(keys.size()), counts(keys.size());
		GpuIndex::Stats stats{};
		std::printf("%-34s ", "key bin larger than capacity");
		GpuIndex::Result r = GpuIndex::processBucket(keyPacked.words.data(), 30, posPacked.words.data(), 33, keys.size(), 16, positions.words.data(), sink,
			sortedPos.data(), uniqueKeys.data(), counts.data(), stats);
		unsetenv("GA_GPU_MAX_RECORDS");
		if (!r.fallback || std::strcmp(r.fallbackReason, "key_bin_larger_than_capacity") != 0) { std::printf("  FAIL: expected bin fallback\n"); failures++; }
		else std::printf("fallback=%s OK\n", r.fallbackReason);
	}
	// G8 (B3): simulated out-of-memory (test hook read by init()). GA_GPUIDX_FAULT_OOM=skip:count.
	{
		make(300000, 40000, 30, 33, keys, values, true);
		GpuIndex::finish();
		// Two failures: keysA fails, the cache flush + retry fails too -> single batch impossible -> batches of n/2.
		setenv("GA_GPUIDX_FAULT_OOM", "0:2", 1);
		GpuIndex::init();
		runCase("OOM on single batch: multi-batch", keys, values, 30, 33, nullptr, nullptr, Expect{0, 2, -1, 1});
		GpuIndex::finish();
		// Every allocation fails: CPU fallback.
		setenv("GA_GPUIDX_FAULT_OOM", "0:100000", 1);
		GpuIndex::init();
		{
			Packed keyPacked, posPacked, positions;
			keyPacked.init(30, keys.size()); posPacked.init(33, keys.size()); positions.init(33, keys.size());
			for (size_t i = 0; i < keys.size(); i++) { keyPacked.set(i, keys[i]); posPacked.set(i, values[i]); }
			Sink sink; sink.startWidth = 19; sink.kmerWidth = 30;
			std::vector<uint64_t> sortedPos(keys.size()); std::vector<uint32_t> uniqueKeys(keys.size()), counts(keys.size());
			GpuIndex::Stats stats{};
			std::printf("%-34s ", "OOM always: CPU fallback");
			GpuIndex::Result r = GpuIndex::processBucket(keyPacked.words.data(), 30, posPacked.words.data(), 33, keys.size(), 19, positions.words.data(), sink,
				sortedPos.data(), uniqueKeys.data(), counts.data(), stats);
			if (!r.fallback || std::strcmp(r.fallbackReason, "device_memory") != 0) { std::printf("  FAIL: expected device_memory fallback\n"); failures++; }
			else std::printf("fallback=%s retries=%d OK\n", r.fallbackReason, stats.retries);
		}
		GpuIndex::finish();
		// The MPHF arrays fail (after the 8 single-batch blocks): GPU grouping + CPU tail, a correct non-fallback result.
		setenv("GA_GPUIDX_FAULT_OOM", "8:2", 1);
		GpuIndex::init();
		runCase("OOM on MPHF arrays: group only", keys, values, 30, 33, nullptr, nullptr, kGroup);
		unsetenv("GA_GPUIDX_FAULT_OOM");
		GpuIndex::finish();
		GpuIndex::init();
	}
	// Lifetime: finish() must return every block; init() again (a second index in the same process) must work.
	{
		const size_t live = GpuIndex::finish();
		std::printf("%-34s live_after_finish=%zu %s\n", "finish() after the cases", live, live == 0 ? "OK" : "FAIL");
		if (live != 0) failures++;
		GpuIndex::init();
		make(200000, 30000, 30, 33, keys, values, true);
		runCase("second init: skewed [full]", keys, values, 30, 33, nullptr, nullptr, kFull);
		const size_t live2 = GpuIndex::finish();
		std::printf("%-34s live_after_finish=%zu %s\n", "finish() after second init", live2, live2 == 0 ? "OK" : "FAIL");
		if (live2 != 0) failures++;
		GpuIndex::init();
	}
	// Concurrency (A1): several host threads call processBucket at once (the GPU lock serialises the device part; the
	// pinned pool, statistics and copy-out run concurrently). Every result is checked against the reference.
	{
		const size_t threads = quick ? 4 : 8, perThread = quick ? 3 : 5;
		std::vector<std::vector<uint32_t>> threadKeys(threads * perThread);
		std::vector<std::vector<uint64_t>> threadValues(threads * perThread);
		for (size_t i = 0; i < threadKeys.size(); i++)
		{
			const size_t n = 50000 + (random() % 400000);
			make(n, std::max<size_t>(1, n / (2 + random() % 20)), 30, 33, threadKeys[i], threadValues[i], i % 2 == 0);
		}
		const int before = failures;
		std::vector<std::thread> pool;
		for (size_t t = 0; t < threads; t++)
		{
			pool.emplace_back([&, t]()
			{
				for (size_t r = 0; r < perThread; r++)
				{
					const size_t i = t * perThread + r;
					runCase(("concurrent t" + std::to_string(t) + " b" + std::to_string(r)).c_str(), threadKeys[i], threadValues[i], 30, 33, nullptr, nullptr, kFull);
				}
			});
		}
		for (auto& thread : pool) thread.join();
		const size_t live = GpuIndex::finish();
		std::printf("%-34s threads=%zu buckets=%zu new_failures=%d live_after_finish=%zu %s\n", "concurrent stress", threads, threads * perThread,
			failures.load() - before, live, (failures.load() == before && live == 0) ? "OK" : "FAIL");
		if (live != 0) failures++;
	}
	std::printf("%s: %d failure(s)\n", failures.load() ? "FAILED" : "PASSED", failures.load());
	return failures.load() ? 1 : 0;
}
