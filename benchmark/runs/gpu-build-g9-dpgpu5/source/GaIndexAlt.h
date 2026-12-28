// Alternative construction of one minimizer bucket (MinimizerSeeder.cpp lines 425-474 of
// upstream 3c048f2). Output arrays (locator, startPos, kmerCheck, positions) are identical to the
// upstream code, element order included.
//
// GA_INDEX_MODE=original|cpu|gpu   (default original: upstream code path, untouched)
//   cpu: stable grouping by std::sort on (kmer << 32 | arrival), BBHash looked up once per distinct
//        k-mer instead of twice per record, positions written in upstream order.
//   gpu: whole bucket on the GPU (unpack, radix sort, RLE, BBHash-identical MPHF, placement, sdsl
//        packing). If the bucket does not fit in device memory: GPU grouping + the cpu-mode tail.
// GA_GPU_PIPELINE=full|group       (gpu mode; group forces GPU grouping + CPU tail)
// GA_INDEX_VERIFY=1                (also run the upstream code and compare every array, order included)
#ifndef GaIndexAlt_h
#define GaIndexAlt_h

#include <algorithm>
#include <chrono>
#include <condition_variable>
#include <mutex>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <map>
#include <memory>
#include <sstream>
#include <string>
#include <type_traits>
#include <vector>
#include <sdsl/int_vector.hpp>
#include "GpuIndex.h"
#include "GaNvtx.h"

namespace GaIndex
{
	enum Mode { Original = 0, Cpu = 1, Gpu = 2 };
	using Clock = std::chrono::steady_clock;

	inline double msSince(Clock::time_point start)
	{
		return std::chrono::duration<double, std::milli>(Clock::now() - start).count();
	}

	[[noreturn]] inline void fail(const char* what, size_t bucket, size_t a, size_t b)
	{
		std::fprintf(stderr, "IDXVERIFY bucket=%zu result=FAIL what=%s a=%zu b=%zu\n", bucket, what, a, b);
		std::fflush(stderr);
		std::abort();
	}

	// G8 (profile full339-t20-g8h): all 20 bucket threads touched and page-locked their arrays at once (~11 GB of memset and
	// cudaHostRegister in parallel), so the first bucket reached the GPU only after 0.51 s. GA_GPUIDX_PREPARE_SLOTS limits how
	// many buckets prepare at the same time (default 2, runs/gpu-assess-g8i; 0 = unlimited, the G7 behaviour); later buckets prepare while the GPU
	// works on earlier ones (one bucket takes ~0.22 s on the GPU).
	struct PrepareSlots
	{
		std::mutex mutex;
		std::condition_variable changed;
		size_t used = 0;
		static size_t limit()
		{
			static const size_t value = []
			{
				const char* text = std::getenv("GA_GPUIDX_PREPARE_SLOTS");
				size_t parsed = 2;
				if (text != nullptr)
				{
					char* end = nullptr;
					parsed = size_t(std::strtoull(text, &end, 10));
					if (*text == 0 || end == nullptr || *end != 0 || *text == '-')
					{
						std::fprintf(stderr, "GAINDEX GA_GPUIDX_PREPARE_SLOTS must be a non-negative integer (0 = unlimited), got '%s'\n", text);
						std::abort();
					}
				}
				std::fprintf(stderr, "GAINDEX prepare_slots=%zu%s\n", parsed, parsed == 0 ? " (unlimited)" : "");
				return parsed;
			}();
			return value;
		}
		void acquire()
		{
			if (limit() == 0) return;
			std::unique_lock<std::mutex> lock(mutex);
			changed.wait(lock, [&]() { return used < limit(); });
			used++;
		}
		void release()
		{
			if (limit() == 0) return;
			std::lock_guard<std::mutex> lock(mutex);
			used--;
			changed.notify_one();
		}
	};
	inline PrepareSlots& prepareSlots() { static PrepareSlots value; return value; }
	// Scope guard: the slot is released on every path out of the prepare block (review g8hl L3).
	struct PrepareSlotGuard
	{
		bool held = true;
		PrepareSlotGuard() { prepareSlots().acquire(); }
		void release() { if (held) { held = false; prepareSlots().release(); } }
		~PrepareSlotGuard() { release(); }
		PrepareSlotGuard(const PrepareSlotGuard&) = delete;
		PrepareSlotGuard& operator=(const PrepareSlotGuard&) = delete;
	};

	inline Mode mode()
	{
		static const Mode value = []
		{
			const char* text = std::getenv("GA_INDEX_MODE");
			if (text == nullptr || *text == 0 || std::strcmp(text, "original") == 0) return Original;
			if (std::strcmp(text, "cpu") == 0) return Cpu;
			if (std::strcmp(text, "gpu") == 0) return Gpu;
			std::fprintf(stderr, "GAINDEX unknown GA_INDEX_MODE=%s\n", text);
			std::abort();
		}();
		return value;
	}

	inline bool verify()
	{
		static const bool value = []
		{
			const char* text = std::getenv("GA_INDEX_VERIFY");
			return text != nullptr && *text != 0 && std::strcmp(text, "0") != 0;
		}();
		return value;
	}

	inline void initialize(size_t numBuckets)
	{
		static const char* names[] = {"original", "cpu", "gpu"};
		std::fprintf(stderr, "GAINDEX mode=%s verify=%d buckets=%zu\n", names[mode()], (mode() != Original && verify()) ? 1 : 0, numBuckets);
		if (mode() == Gpu) GpuIndex::init();
	}

	// G8 (A2): after every bucket thread has joined. Releases the GPU block cache / pinned slots and checks for leaks.
	inline void finish()
	{
		if (mode() != Gpu) return;
		const size_t live = GpuIndex::finish();
		if (live != 0)
		{
			std::fprintf(stderr, "GAINDEX %zu device bytes still allocated after the index was built\n", live);
			std::abort();
		}
	}

	// G8 (A2): upstream line 444 computes log2(n)+1 as a double and narrows it to uint8_t. For n == 0 that is -inf, an
	// undefined conversion; with the measured compiler (gcc 14.1 -O3, x86-64) it yields 0 and sdsl then picks width 64
	// (tested: runs/gpu-verify/post-g8-tests/log2zero-probe, run-time n, -O3 -> 64; UBSan flags n == 0). The same width,
	// without the undefined conversion.
	inline unsigned startPosWidthFor(size_t n)
	{
		if (n == 0) return 64;
		sdsl::int_vector<0> probe;
		probe.width(log2(n)+1); // same expression as upstream line 444 for n >= 1
		return probe.width();
	}

	inline size_t packedBytes(const sdsl::int_vector<0>& vector)
	{
		return ((vector.size() * vector.width() + 63) / 64) * sizeof(uint64_t);
	}

	// Stable grouping on the CPU: sorting (key << 32 | arrival index) equals a stable sort by key.
	inline size_t cpuGroup(const sdsl::int_vector<0>& kmers, const sdsl::int_vector<0>& positions, size_t bucket,
		uint64_t* sortedPos, uint32_t* uniqueKeys, uint32_t* counts)
	{
		const size_t n = kmers.size();
		if (kmers.width() > 32 || n >= (size_t(1) << 32)) fail("cpu_group_limits", bucket, kmers.width(), n);
		std::vector<uint64_t> order(n);
		for (size_t i = 0; i < n; i++) order[i] = (uint64_t(kmers[i]) << 32) | i;
		std::sort(order.begin(), order.end());
		size_t unique = 0;
		for (size_t j = 0; j < n; j++)
		{
			const uint32_t key = static_cast<uint32_t>(order[j] >> 32);
			sortedPos[j] = positions[order[j] & 0xFFFFFFFFULL];
			if (unique == 0 || uniqueKeys[unique - 1] != key)
			{
				uniqueKeys[unique] = key;
				counts[unique] = 0;
				unique += 1;
			}
			counts[unique - 1] += 1;
		}
		return unique;
	}

	template <typename Bucket>
	class BucketSink : public GpuIndex::Sink
	{
	public:
		BucketSink(Bucket& bucket, unsigned startPosWidth, unsigned kmerWidth) : bucket(bucket), startPosWidth(startPosWidth), kmerWidth(kmerWidth) {}
		void allocate(size_t unique, uint64_t** startPosWords, uint64_t** kmerCheckWords) override
		{
			bucket.startPos.width(startPosWidth);
			bucket.startPos.resize(unique + 1);
			bucket.kmerCheck.width(kmerWidth);
			bucket.kmerCheck.resize(unique);
			*startPosWords = bucket.startPos.data();
			*kmerCheckWords = bucket.kmerCheck.data();
		}
		void locator(const char* bytes, size_t size) override
		{
			locatorBytes.assign(bytes, size);
		}
		Bucket& bucket;
		unsigned startPosWidth;
		unsigned kmerWidth;
		std::string locatorBytes;
	};

	template <typename Locator>
	std::string saveLocator(const Locator& locator)
	{
		std::ostringstream stream;
		locator.save(stream);
		return stream.str();
	}

	// Compare two boomphf::mphf serialisations: identical bytes up to the final hash, final hash as a map
	// (std::unordered_map iteration order is not part of the structure).
	inline void compareLocatorBytes(const std::string& reference, const std::string& candidate, size_t bucket)
	{
		auto finalHashOffset = [&](const std::string& bytes)
		{
			size_t offset = sizeof(double) + sizeof(int) + 2 * sizeof(uint64_t);
			int levels = 0;
			std::memcpy(&levels, bytes.data() + sizeof(double), sizeof(int));
			for (int level = 0; level < levels; level++)
			{
				uint64_t nchar = 0;
				std::memcpy(&nchar, bytes.data() + offset + sizeof(uint64_t), sizeof(uint64_t));
				offset += 2 * sizeof(uint64_t) + nchar * sizeof(uint64_t);
				size_t ranks = 0;
				std::memcpy(&ranks, bytes.data() + offset, sizeof(size_t));
				offset += sizeof(size_t) + ranks * sizeof(uint64_t);
			}
			return offset;
		};
		auto finalHash = [&](const std::string& bytes, size_t offset)
		{
			std::map<uint64_t, uint64_t> result;
			size_t count = 0;
			std::memcpy(&count, bytes.data() + offset, sizeof(size_t));
			offset += sizeof(size_t);
			for (size_t i = 0; i < count; i++)
			{
				uint64_t key = 0, value = 0;
				std::memcpy(&key, bytes.data() + offset, sizeof(uint64_t));
				std::memcpy(&value, bytes.data() + offset + sizeof(uint64_t), sizeof(uint64_t));
				offset += 2 * sizeof(uint64_t);
				result[key] = value;
			}
			if (offset != bytes.size()) fail("locator_trailing_bytes", bucket, offset, bytes.size());
			return result;
		};
		const size_t referenceOffset = finalHashOffset(reference);
		const size_t candidateOffset = finalHashOffset(candidate);
		if (referenceOffset != candidateOffset) fail("locator_layout", bucket, referenceOffset, candidateOffset);
		if (std::memcmp(reference.data(), candidate.data(), referenceOffset) != 0)
		{
			size_t first = 0;
			while (reference[first] == candidate[first]) first++;
			fail("locator_bytes", bucket, first, referenceOffset);
		}
		if (finalHash(reference, referenceOffset) != finalHash(candidate, candidateOffset)) fail("locator_final_hash", bucket, 0, 0);
	}

	// Returns false when this code cannot build the bucket (key width > 32 or n >= 2^32 for the CPU grouping); the caller
	// then runs the upstream code. Nothing has been modified in that case.
	template <typename Bucket>
	bool buildBucket(Bucket& bucket, sdsl::int_vector<0>& kmers, sdsl::int_vector<0>& positionsIn, size_t thread, size_t minimizerLength)
	{
		using Locator = typename std::remove_pointer<decltype(bucket.locator)>::type;
		const auto start = Clock::now();
		const size_t n = kmers.size();
		const bool check = verify();
		const unsigned startPosWidth = startPosWidthFor(n);
		const unsigned kmerWidth = minimizerLength * 2;
		const bool cpuGroupable = kmers.width() <= 32 && n < (size_t(1) << 32);
		if (!cpuGroupable)
		{
			std::fprintf(stderr, "GAINDEX bucket=%zu fallback=upstream reason=unsupported_shape key_width=%u n=%zu\n", thread, (unsigned)kmers.width(), n);
			return false;
		}

		std::unique_ptr<uint64_t[]> sortedPos(new uint64_t[n ? n : 1]);
		std::unique_ptr<uint32_t[]> uniqueKeys(new uint32_t[n ? n : 1]);
		std::unique_ptr<uint32_t[]> counts(new uint32_t[n ? n : 1]);
		GpuIndex::Stats gpu{};
		BucketSink<Bucket> sink(bucket, startPosWidth, kmerWidth);
		size_t unique = 0;
		bool full = false;
		double prepareMs = 0, registerMs = 0, prepareWaitMs = 0;
		const char* fallbackReason = nullptr;
		if (n > 0 && mode() == Cpu)
		{
			unique = cpuGroup(kmers, positionsIn, thread, sortedPos.get(), uniqueKeys.get(), counts.get());
		}
		else if (n > 0)
		{
			// Outside the GPU lock (in parallel over buckets): allocate and touch the output, page-lock
			// inputs and output so that the copies inside the lock run at full PCIe speed.
			auto step = Clock::now();
			PrepareSlotGuard slot;
			const double slotWaitMs = msSince(step);
			GA_RANGE_PUSH("prepare_register");
			step = Clock::now();
			bucket.positions.resize(n);
			std::memset(bucket.positions.data(), 0, packedBytes(bucket.positions));
			prepareMs = msSince(step);
			step = Clock::now();
			const bool registeredKmers = GpuIndex::registerHost(kmers.data(), packedBytes(kmers));
			const bool registeredInput = GpuIndex::registerHost(positionsIn.data(), packedBytes(positionsIn));
			const bool registeredOutput = GpuIndex::registerHost(bucket.positions.data(), packedBytes(bucket.positions));
			registerMs = msSince(step);
			GA_RANGE_POP();
			slot.release();
			prepareWaitMs = slotWaitMs;
			const GpuIndex::Result result = GpuIndex::processBucket(kmers.data(), kmers.width(), positionsIn.data(), positionsIn.width(), n,
				startPosWidth, bucket.positions.data(), sink, sortedPos.get(), uniqueKeys.get(), counts.get(), gpu);
			step = Clock::now();
			if (registeredKmers) GpuIndex::unregisterHost(kmers.data());
			if (registeredInput) GpuIndex::unregisterHost(positionsIn.data());
			if (registeredOutput) GpuIndex::unregisterHost(bucket.positions.data());
			registerMs += msSince(step);
			unique = result.unique;
			full = result.full;
			if (result.fallback)
			{
				// G8 (A5): GPU could not take the bucket; same grouping on the CPU (logged, never reported as a GPU run).
				fallbackReason = result.fallbackReason;
				std::fprintf(stderr, "GAINDEX bucket=%zu fallback=cpu_group reason=%s\n", thread, fallbackReason);
				unique = cpuGroup(kmers, positionsIn, thread, sortedPos.get(), uniqueKeys.get(), counts.get());
				full = false;
			}
		}
		const double groupMs = msSince(start);

		double bbhashMs = 0, lookupMs = 0, scatterMs = 0, verifyMs = 0;
		std::vector<uint64_t> referenceKeys;
		if (check)
		{
			// Upstream lines 427-440: sorted distinct keys.
			const auto verifyStart = Clock::now();
			sdsl::int_vector<0> sortedKmers;
			sortedKmers = kmers;
			std::sort(sortedKmers.begin(), sortedKmers.end(), [](uint64_t left, uint64_t right) { return left < right; });
			size_t current = std::numeric_limits<size_t>::max();
			for (uint64_t kmer : sortedKmers)
			{
				if (kmer == current) continue;
				current = kmer;
				referenceKeys.push_back(current);
			}
			if (referenceKeys.size() != unique) fail("locator_keys_size", thread, referenceKeys.size(), unique);
			verifyMs += msSince(verifyStart);
		}

		if (full)
		{
			GA_RANGE("locator_load");
			auto step = Clock::now();
			Locator* locator = new Locator();
			std::istringstream stream(sink.locatorBytes);
			locator->load(stream);
			bucket.locator = locator;
			bbhashMs = msSince(step);
			if (bucket.locator->nbKeys() != unique) fail("nbkeys", thread, bucket.locator->nbKeys(), unique);
		}
		else
		{
			// Grouping only (cpu mode, or gpu bucket too large for the device): finish on the CPU.
			GA_RANGE("cpu_tail");
			size_t total = 0;
			for (size_t j = 0; j < unique; j++)
			{
				if (counts[j] == 0) fail("zero_count", thread, j, 0);
				if (j > 0 && uniqueKeys[j - 1] >= uniqueKeys[j]) fail("keys_not_increasing", thread, j, uniqueKeys[j]);
				total += counts[j];
			}
			if (total != n) fail("count_sum", thread, total, n);
			std::vector<uint64_t> locatorKeys(uniqueKeys.get(), uniqueKeys.get() + unique);
			if (check)
			{
				for (size_t j = 0; j < unique; j++) if (referenceKeys[j] != locatorKeys[j]) fail("locator_keys", thread, j, referenceKeys[j]);
			}
			if (!check)
			{
				sdsl::int_vector<0> emptyKmers, emptyPositions;
				kmers.swap(emptyKmers);
				positionsIn.swap(emptyPositions);
			}
			auto step = Clock::now();
			bucket.locator = new Locator(locatorKeys.size(), locatorKeys, 1, 2, true, false);
			bbhashMs = msSince(step);
			std::vector<uint64_t>().swap(locatorKeys);

			step = Clock::now();
			bucket.startPos.width(startPosWidth);
			bucket.startPos.resize(bucket.locator->nbKeys() + 1);
			bucket.kmerCheck.width(kmerWidth);
			bucket.kmerCheck.resize(bucket.locator->nbKeys());
			sdsl::util::set_to_value(bucket.startPos, 0);
			if (bucket.locator->nbKeys() != unique) fail("nbkeys", thread, bucket.locator->nbKeys(), unique);
			std::vector<uint64_t> index(unique);
			for (size_t j = 0; j < unique; j++)
			{
				const uint64_t m = bucket.locator->lookup(uniqueKeys[j]);
				if (m >= unique || bucket.startPos[m] != 0) fail("mphf_not_bijective", thread, j, m);
				index[j] = m;
				bucket.startPos[m] = counts[j];
				bucket.kmerCheck[m] = uniqueKeys[j];
			}
			lookupMs = msSince(step);

			step = Clock::now();
			for (size_t i = 1; i < bucket.startPos.size(); i++)
			{
				bucket.startPos[i] += bucket.startPos[i-1];
			}
			if (bucket.startPos[bucket.startPos.size()-1] != n) fail("prefix_total", thread, bucket.startPos[bucket.startPos.size()-1], n);
			bucket.positions.resize(n);
			size_t groupStart = 0;
			for (size_t j = 0; j < unique; j++)
			{
				const size_t count = counts[j];
				const size_t first = bucket.startPos[index[j]] - count;
				for (size_t r = 0; r < count; r++)
				{
					bucket.positions[first + count - 1 - r] = sortedPos[groupStart + r];
				}
				groupStart += count;
				bucket.startPos[index[j]] = first;
			}
			scatterMs = msSince(step);
		}

		if (check)
		{
			const auto verifyStart = Clock::now();
			// Reference locator built by upstream code from the upstream key list.
			Locator* reference = new Locator(referenceKeys.size(), referenceKeys, 1, 2, true, false);
			compareLocatorBytes(saveLocator(*reference), saveLocator(*bucket.locator), thread);
			for (size_t j = 0; j < referenceKeys.size(); j++)
			{
				if (reference->lookup(referenceKeys[j]) != bucket.locator->lookup(referenceKeys[j])) fail("locator_lookup", thread, j, referenceKeys[j]);
			}
			// Upstream lines 444-474 on the same inputs with the reference locator.
			sdsl::int_vector<0> startPos, kmerCheck, positions;
			// Independent copy of upstream line 444 for n >= 1. For n == 0 upstream narrows -inf to uint8_t (undefined);
			// the reference uses the width that conversion gave with the measured compiler (64), stated explicitly.
			if (kmers.size() == 0) startPos.width(64);
			else startPos.width(log2(kmers.size())+1);
			startPos.resize(reference->nbKeys() + 1);
			kmerCheck.width(minimizerLength * 2);
			kmerCheck.resize(reference->nbKeys());
			sdsl::util::set_to_value(startPos, 0);
			for (size_t i = 0; i < kmers.size(); i++)
			{
				uint64_t kmer = kmers[i];
				size_t m = reference->lookup(kmer);
				startPos[m] += 1;
				kmerCheck[m] = kmer;
			}
			for (size_t i = 1; i < startPos.size(); i++) startPos[i] += startPos[i-1];
			positions.width(bucket.positions.width());
			positions.resize(kmers.size());
			for (size_t i = 0; i < kmers.size(); i++)
			{
				size_t m = reference->lookup(kmers[i]);
				startPos[m] -= 1;
				positions[startPos[m]] = positionsIn[i];
			}
			delete reference;
			if (startPos.width() != bucket.startPos.width() || startPos.size() != bucket.startPos.size()) fail("startpos_shape", thread, startPos.size(), bucket.startPos.size());
			if (kmerCheck.width() != bucket.kmerCheck.width() || kmerCheck.size() != bucket.kmerCheck.size()) fail("kmercheck_shape", thread, kmerCheck.size(), bucket.kmerCheck.size());
			if (positions.width() != bucket.positions.width() || positions.size() != bucket.positions.size()) fail("positions_shape", thread, positions.size(), bucket.positions.size());
			for (size_t i = 0; i < startPos.size(); i++) if (startPos[i] != bucket.startPos[i]) fail("startpos", thread, i, startPos[i]);
			for (size_t i = 0; i < kmerCheck.size(); i++) if (kmerCheck[i] != bucket.kmerCheck[i]) fail("kmercheck", thread, i, kmerCheck[i]);
			for (size_t i = 0; i < positions.size(); i++) if (positions[i] != bucket.positions[i]) fail("positions", thread, i, positions[i]);
			verifyMs += msSince(verifyStart);
			std::fprintf(stderr, "IDXVERIFY bucket=%zu n=%zu unique=%zu full=%d result=OK locator_bytes=%zu startpos=%zu kmercheck=%zu positions=%zu\n",
				thread, n, unique, full ? 1 : 0, sink.locatorBytes.size(), startPos.size(), kmerCheck.size(), positions.size());
		}
		if (full && !check)
		{
			sdsl::int_vector<0> emptyKmers, emptyPositions;
			kmers.swap(emptyKmers);
			positionsIn.swap(emptyPositions);
		}
		std::fprintf(stderr, "IDXB bucket=%zu mode=%s full=%d n=%zu unique=%zu prepare_wait_ms=%.3f prepare_ms=%.3f register_ms=%.3f group_ms=%.3f bbhash_ms=%.3f lookup_ms=%.3f scatter_ms=%.3f verify_ms=%.3f total_ms=%.3f fallback=%s\n",
			thread, mode() == Cpu ? "cpu" : "gpu", full ? 1 : 0, n, unique, prepareWaitMs, prepareMs, registerMs, groupMs, bbhashMs, lookupMs, scatterMs, verifyMs, msSince(start),
			fallbackReason ? fallbackReason : "none");
		if (mode() == Gpu && n > 0)
		{
			std::fprintf(stderr, "GPUIDX bucket=%zu n=%zu unique=%zu full=%d batches=%zu capacity=%zu wait_ms=%.3f plan_ms=%.3f hist_ms=%.3f h2d_ms=%.3f unpack_ms=%.3f sort_ms=%.3f rle_ms=%.3f mphf_ms=%.3f place_ms=%.3f pack_ms=%.3f d2h_ms=%.3f free_ms=%.3f gpu_total_ms=%.3f h2d_bytes=%zu d2h_bytes=%zu device_used_peak_mib=%zu final_hash_keys=%zu copy_out_ms=%.3f cache_hits=%llu cache_misses=%llu "
				"bucket_cache_hits=%llu bucket_cache_misses=%llu bucket_mallocs=%llu bucket_frees=%llu bucket_malloc_ms=%.3f process_live_peak_mib=%.1f process_reserved_peak_mib=%.1f event_h2d_ms=%.3f event_kernel_ms=%.3f event_d2h_ms=%.3f retries=%d fallback=%s\n",
				thread, n, unique, gpu.fullPipeline, gpu.batches, gpu.capacity, gpu.waitMs, gpu.planMs, gpu.histMs, gpu.h2dMs, gpu.unpackMs, gpu.sortMs, gpu.rleMs,
				gpu.mphfMs, gpu.placeMs, gpu.packMs, gpu.d2hMs, gpu.freeMs, gpu.totalMs, gpu.h2dBytes, gpu.d2hBytes, gpu.deviceUsedPeakBytes >> 20, gpu.finalHashKeys,
				gpu.copyOutMs, (unsigned long long)gpu.cacheHits, (unsigned long long)gpu.cacheMisses,
				(unsigned long long)gpu.bucketCacheHits, (unsigned long long)gpu.bucketCacheMisses, (unsigned long long)gpu.bucketMallocs,
				(unsigned long long)gpu.bucketFrees, gpu.bucketMallocMs, gpu.processLivePeakBytes / 1048576.0, gpu.processReservedPeakBytes / 1048576.0,
				gpu.eventH2dMs, gpu.eventKernelMs, gpu.eventD2hMs, gpu.retries, fallbackReason ? fallbackReason : "none");
		}
		return true;
	}
}

#endif
