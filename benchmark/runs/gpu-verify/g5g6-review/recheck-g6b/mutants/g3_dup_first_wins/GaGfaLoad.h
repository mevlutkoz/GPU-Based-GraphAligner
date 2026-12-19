#ifndef GaGfaLoad_h
#define GaGfaLoad_h

// G5: fast GFA loading. GA_GFALOAD_MODE=original|fast (default original), GA_GFALOAD_VERIFY=1,
// GA_GFALOAD_THREADS (default: CPUs in the affinity mask).
//
// Upstream GfaGraph::LoadFromStream is single threaded: zlib inflate (zstr), std::getline, a stringstream per line
// and DNAString encoding of every base. The fast path produces the same GfaGraph:
//   - a producer thread decompresses with ISA-L (igzip) into line-aligned chunks;
//   - the main thread walks the lines in file order and does everything order dependent exactly like upstream
//     (getNameId is the upstream function itself, the L-line code is copied verbatim);
//   - S-line sequences are encoded by worker threads with the upstream DNAString::operator= and moved into
//     result.nodes in file order at the end (a later S line for the same name still wins);
//   - the final checks, sort and de-duplication are copied verbatim from upstream.
// Inputs the fast path does not handle (zlib-wrapped .gz, unreadable file) go to the upstream loader.

#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <exception>
#include <fcntl.h>
#include <memory>
#include <mutex>
#include <sched.h>
#include <string>
#include <thread>
#include <tuple>
#include <unistd.h>
#include <unordered_map>
#include <vector>
#include <isa-l/igzip_lib.h>
#include "GfaGraph.h"
#include "CommonUtils.h"
#include "ThreadReadAssertion.h"

// Defined (with external linkage) in upstream GfaGraph.cpp; the post-processing sort below needs them as upstream does.
bool operator<(const NodePos& left, const NodePos& right);
bool operator>(const NodePos& left, const NodePos& right);
size_t getNameId(std::unordered_map<std::string, size_t>& assigned, const std::string& name, std::vector<DNAString>& nodeSeqs, std::vector<std::string>& originalNodeName);

struct GaGfaLoad
{
	enum Mode { Original, Fast };
	static Mode mode()
	{
		const char* text = std::getenv("GA_GFALOAD_MODE");
		if (text == nullptr || std::string(text) == "original") return Original;
		if (std::string(text) == "fast") return Fast;
		fprintf(stderr, "GA_GFALOAD_MODE must be original or fast\n");
		std::abort();
	}
	static bool verify()
	{
		const char* text = std::getenv("GA_GFALOAD_VERIFY");
		return text != nullptr && std::string(text) == "1";
	}
	static size_t threads()
	{
		if (const char* text = std::getenv("GA_GFALOAD_THREADS")) return std::max<size_t>(1, std::strtoull(text, nullptr, 10));
		cpu_set_t set;
		CPU_ZERO(&set);
		if (sched_getaffinity(0, sizeof(set), &set) == 0) return std::max(1, CPU_COUNT(&set));
		return std::max(1u, std::thread::hardware_concurrency());
	}
	using Clock = std::chrono::steady_clock;
	static double ms(Clock::time_point a, Clock::time_point b) { return std::chrono::duration<double, std::milli>(b - a).count(); }

	// ---------------------------------------------------------------- byte source (ISA-L inflate or plain read)
	class Source
	{
	public:
		Source(int fd, bool gzip) : fd(fd), gzip(gzip), in(kInput)
		{
			if (gzip)
			{
				state.reset(new inflate_state);
				isal_inflate_init(state.get());
				state->crc_flag = ISAL_GZIP;
				state->next_in = nullptr;
				state->avail_in = 0;
			}
		}
		~Source() { close(fd); }
		// Fills out[0, cap) and returns the number of bytes written; 0 only at the end of the data.
		size_t produce(char* out, size_t cap)
		{
			if (!gzip)
			{
				size_t done = 0;
				while (done < cap)
				{
					ssize_t got = read(fd, out + done, cap - done);
					if (got < 0) throw std::runtime_error("GFA read failed");
					if (got == 0) break;
					done += (size_t)got;
				}
				return done;
			}
			if (finished) return 0;
			state->next_out = reinterpret_cast<uint8_t*>(out);
			state->avail_out = (uint32_t)std::min<size_t>(cap, UINT32_MAX);
			const uint32_t start = state->avail_out;
			while (state->avail_out > 0)
			{
				if (state->avail_in == 0 && !inputEnd) refill();
				if (memberDone)
				{
					// zstr starts a new inflater when input remains after a gzip member (concatenated members).
					if (state->avail_in == 0 && inputEnd) { finished = true; break; }
					uint8_t* nextIn = state->next_in;
					uint32_t availIn = state->avail_in;
					isal_inflate_reset(state.get());
					state->crc_flag = ISAL_GZIP;
					state->next_in = nextIn;
					state->avail_in = availIn;
					memberDone = false;
				}
				const uint32_t beforeIn = state->avail_in, beforeOut = state->avail_out;
				int ret = isal_inflate(state.get());
				if (ret < 0) throw std::runtime_error("ISA-L inflate error " + std::to_string(ret));
				if (state->block_state == ISAL_BLOCK_FINISH) { memberDone = true; continue; }
				if (state->avail_in == 0 && inputEnd && beforeIn == state->avail_in && beforeOut == state->avail_out)
					throw std::runtime_error("truncated gzip input");
			}
			return start - state->avail_out;
		}
	private:
		static constexpr size_t kInput = 8 << 20;
		void refill()
		{
			ssize_t got = read(fd, in.data(), in.size());
			if (got < 0) throw std::runtime_error("GFA read failed");
			if (got == 0) { inputEnd = true; return; }
			state->next_in = reinterpret_cast<uint8_t*>(in.data());
			state->avail_in = (uint32_t)got;
		}
		int fd;
		bool gzip;
		std::vector<char> in;
		std::unique_ptr<inflate_state> state;
		bool inputEnd = false, memberDone = false, finished = false;
	};

	// ---------------------------------------------------------------- pipeline pieces
	// Chunk buffers are recycled: a fresh 64 MiB allocation per chunk costs a page fault per 4 KiB page.
	struct Pool
	{
		std::mutex mutex;
		std::vector<std::unique_ptr<char[]>> free;
		size_t standard = 0;
		std::unique_ptr<char[]> take(size_t cap)
		{
			if (cap == standard)
			{
				std::lock_guard<std::mutex> lock(mutex);
				if (!free.empty()) { auto b = std::move(free.back()); free.pop_back(); return b; }
			}
			return std::unique_ptr<char[]>(new char[cap]);
		}
		void give(std::unique_ptr<char[]> b, size_t cap)
		{
			if (cap != standard || !b) return;
			std::lock_guard<std::mutex> lock(mutex);
			free.push_back(std::move(b));
		}
	};
	struct Chunk
	{
		Pool* pool = nullptr;
		std::unique_ptr<char[]> data;
		size_t cap = 0;
		size_t size = 0;
		~Chunk() { if (pool) pool->give(std::move(data), cap); }
	};
	struct Task
	{
		size_t id;
		const char* seq;       // first character of the sequence token
		const char* lineEnd;
		DNAString dna;
		std::exception_ptr error;
	};
	struct ChunkTasks
	{
		std::vector<Task> tasks;   // the chunk itself is kept alive only by its batches
	};
	struct Batch
	{
		std::shared_ptr<Chunk> keep;
		Task* begin;
		size_t count;
	};

	static bool isSpace(char c) { return c == ' ' || c == '\t' || c == '\n' || c == '\v' || c == '\f' || c == '\r'; }

	// Same token rule as `stringstream >> std::string` in the classic locale.
	struct Tokens
	{
		const char* p;
		const char* end;
		std::string next()
		{
			while (p < end && isSpace(*p)) p++;
			const char* start = p;
			while (p < end && !isSpace(*p)) p++;
			return std::string(start, p);
		}
	};

	static void encode(Task& task)
	{
		try
		{
			const char* end = task.seq;
			while (end < task.lineEnd && !isSpace(*end)) end++;
			const std::string seq(task.seq, end);
			task.dna = seq;     // upstream DNAString::operator=(const std::string&), as in `result.nodes[id] = seq;`
		}
		catch (...)
		{
			task.error = std::current_exception();
		}
	}

	// ---------------------------------------------------------------- upstream post-processing (copied verbatim)
	static void finish(GfaGraph& result)
	{
		for (size_t i = 0; i < result.nodes.size(); i++)
		{
			if (result.nodes[i].size() > 0) continue;
			throw CommonUtils::InvalidGraphException { std::string { "Node " + result.originalNodeName[i] + " is present in edges but missing in nodes" } };
		}
		for (auto t : result.edges)
		{
			auto from = std::get<0>(t);
			auto to = std::get<1>(t);
			auto overlap = std::get<2>(t);
			assert(from.id >= 0);
			assert(to.id >= 0);
			assert((size_t)from.id < result.nodes.size());
			assert((size_t)to.id < result.nodes.size());
			if (result.nodes.at((size_t)from.id).size() <= overlap || result.nodes.at((size_t)to.id).size() <= overlap)
			{
				throw CommonUtils::InvalidGraphException { std::string { "Overlap between nodes " + result.originalNodeName.at((size_t)from.id) + " and " + result.originalNodeName.at((size_t)to.id) + " fully contains one of the nodes. Fix the overlap to be strictly smaller than both nodes" } };
			}
		}
		for (const auto& t : result.edges)
		{
			assert(std::get<0>(t).id >= 0);
			assert(std::get<1>(t).id >= 0);
			if ((size_t)std::get<0>(t).id >= result.nodes.size() || result.nodes[(size_t)std::get<0>(t).id].size() == 0)
			{
				throw CommonUtils::InvalidGraphException { std::string { "The graph has an edge between non-existant node(s) " + result.originalNodeName.at((size_t)std::get<0>(t).id) + (std::get<0>(t).end ? "+" : "-") + " and " + result.originalNodeName.at((size_t)std::get<1>(t).id) + (std::get<1>(t).end ? "+" : "-") } };
			}
			if ((size_t)std::get<1>(t).id >= result.nodes.size() || result.nodes[(size_t)std::get<1>(t).id].size() == 0)
			{
				throw CommonUtils::InvalidGraphException { std::string { "The graph has an edge between non-existant node(s) " + result.originalNodeName.at((size_t)std::get<0>(t).id) + (std::get<0>(t).end ? "+" : "-") + " and " + result.originalNodeName.at((size_t)std::get<1>(t).id) + (std::get<1>(t).end ? "+" : "-") } };
			}
		}
		std::sort(result.edges.begin(), result.edges.end(), [](std::tuple<NodePos, NodePos, size_t> left, std::tuple<NodePos, NodePos, size_t> right){
			if (std::get<0>(left) < std::get<0>(right)) return true;
			if (std::get<0>(left) > std::get<0>(right)) return false;
			if (std::get<1>(left) < std::get<1>(right)) return true;
			if (std::get<1>(left) > std::get<1>(right)) return false;
			if (std::get<2>(left) < std::get<2>(right)) return true;
			if (std::get<2>(left) > std::get<2>(right)) return false;
			return false;
		});
		if (result.edges.size() > 0)
		{
			for (size_t i = result.edges.size()-1; i > 0; i--)
			{
				if (result.edges[i] != result.edges[i-1]) continue;
				std::swap(result.edges[i], result.edges.back());
				result.edges.pop_back();
			}
		}
	}

	// L line: verbatim upstream body, only the stringstream source differs.
	static void parseEdge(const char* begin, const char* end, std::unordered_map<std::string, size_t>& nameMapping, GfaGraph& result)
	{
		Tokens sstr { begin, end };
		std::string fromstr;
		std::string tostr;
		std::string fromstart;
		std::string toend;
		std::string dummy;
		std::string overlapstr;
		int overlap = 0;
		dummy = sstr.next();
		assert(dummy == "L");
		fromstr = sstr.next();
		size_t from = getNameId(nameMapping, fromstr, result.nodes, result.originalNodeName);
		fromstart = sstr.next();
		tostr = sstr.next();
		size_t to = getNameId(nameMapping, tostr, result.nodes, result.originalNodeName);
		toend = sstr.next();
		assert(fromstart == "+" || fromstart == "-");
		assert(toend == "+" || toend == "-");
		overlapstr = sstr.next();
		if (overlapstr == "*")
		{
			throw CommonUtils::InvalidGraphException { "Unspecified edge overlaps (*) are not supported" };
		}
		if (overlapstr == "")
		{
			throw CommonUtils::InvalidGraphException { "Edge overlap missing between edges " + fromstr + " and " + tostr };
		}
		assert(overlapstr.size() >= 1);
		size_t charAfterIndex = 0;
		overlap = std::stol(overlapstr, &charAfterIndex, 10);
		if (charAfterIndex != overlapstr.size() - 1 || overlapstr.back() != 'M')
		{
			throw CommonUtils::InvalidGraphException { "Edge overlaps other than exact match are not supported (non supported overlap: " + overlapstr + ")" };
		}
		if (overlap < 0) throw CommonUtils::InvalidGraphException { std::string { "Edge overlap between nodes " + std::to_string(from) + " and " + std::to_string(to) + " is negative" } };
		assert(overlap >= 0);
		NodePos frompos {(int)from, fromstart == "+"};
		NodePos topos {(int)to, toend == "+"};
		result.edges.emplace_back(frompos, topos, overlap);
		result.edges.emplace_back(topos.Reverse(), frompos.Reverse(), overlap);
	}

	// ---------------------------------------------------------------- fast loader
	static GfaGraph loadFast(const std::string& filename, int fd, bool gzip)
	{
		const auto t0 = Clock::now();
		const size_t threadCount = threads();
		const size_t encoders = std::max<size_t>(1, threadCount > 2 ? threadCount - 2 : 1);
		constexpr size_t kChunk = 64 << 20;
		constexpr size_t kQueue = 4;
		Pool pool;
		pool.standard = kChunk;

		// Producer: line-aligned chunks in file order.
		std::mutex qMutex;
		std::condition_variable qChanged;
		std::deque<std::shared_ptr<Chunk>> queue;
		bool producerDone = false;
		bool cancel = false;
		std::exception_ptr producerError;
		double inflateMs = 0;
		size_t totalBytes = 0, chunkCount = 0;
		std::thread producer([&]()
		{
			try
			{
				Source source(fd, gzip);
				std::vector<char> carry;
				bool end = false;
				while (!end)
				{
					size_t cap = std::max(kChunk, carry.size() * 2);
					auto chunk = std::make_shared<Chunk>();
					chunk->pool = &pool;
					chunk->cap = cap;
					chunk->data = pool.take(cap);
					memcpy(chunk->data.get(), carry.data(), carry.size());
					size_t size = carry.size();
					carry.clear();
					while (true)
					{
						while (size < cap)
						{
							const auto a = Clock::now();
							size_t got = source.produce(chunk->data.get() + size, cap - size);
							inflateMs += ms(a, Clock::now());
							if (got == 0) { end = true; break; }
							size += got;
							totalBytes += got;
						}
						if (end) break;
						const char* last = static_cast<const char*>(memrchr(chunk->data.get(), '\n', size));
						if (last != nullptr)
						{
							const size_t keep = (size_t)(last - chunk->data.get()) + 1;
							carry.assign(chunk->data.get() + keep, chunk->data.get() + size);
							size = keep;
							break;
						}
						// A line longer than the chunk: grow it and keep filling.
						std::unique_ptr<char[]> bigger(new char[cap * 2]);
						memcpy(bigger.get(), chunk->data.get(), size);
						pool.give(std::move(chunk->data), chunk->cap);
						chunk->data = std::move(bigger);
						cap *= 2;
						chunk->cap = cap;
					}
					chunk->size = size;
					if (size == 0) continue;
					std::unique_lock<std::mutex> lock(qMutex);
					qChanged.wait(lock, [&]() { return queue.size() < kQueue || cancel; });
					if (cancel) break;
					queue.push_back(chunk);
					chunkCount++;
					qChanged.notify_all();
				}
			}
			catch (...)
			{
				producerError = std::current_exception();
			}
			std::lock_guard<std::mutex> lock(qMutex);
			producerDone = true;
			qChanged.notify_all();
		});

		// Encoder pool.
		std::mutex bMutex;
		std::condition_variable bChanged;
		std::deque<Batch> batches;
		size_t pendingBatches = 0;
		bool stopWorkers = false;
		std::vector<std::thread> workers;
		for (size_t w = 0; w < encoders; w++)
		{
			workers.emplace_back([&]()
			{
				while (true)
				{
					Batch batch;
					{
						std::unique_lock<std::mutex> lock(bMutex);
						bChanged.wait(lock, [&]() { return stopWorkers || !batches.empty(); });
						if (batches.empty()) return;
						batch = batches.front();
						batches.pop_front();
					}
					for (size_t i = 0; i < batch.count; i++) encode(batch.begin[i]);
					batch.keep.reset();
					std::lock_guard<std::mutex> lock(bMutex);
					pendingBatches--;
					bChanged.notify_all();
				}
			});
		}
		auto waitEncoders = [&]()
		{
			std::unique_lock<std::mutex> lock(bMutex);
			bChanged.wait(lock, [&]() { return pendingBatches == 0; });
		};
		auto stopAll = [&]()
		{
			{
				std::lock_guard<std::mutex> lock(bMutex);
				stopWorkers = true;
				bChanged.notify_all();
			}
			for (auto& w : workers) w.join();
			{
				std::lock_guard<std::mutex> lock(qMutex);
				queue.clear();
				cancel = true;
				qChanged.notify_all();
			}
		};

		std::unordered_map<std::string, size_t> nameMapping;
		GfaGraph result;
		std::deque<ChunkTasks> allTasks;
		auto firstTaskError = [&]() -> std::exception_ptr
		{
			for (const auto& chunkTasks : allTasks) for (const auto& task : chunkTasks.tasks) if (task.error) return task.error;
			return nullptr;
		};
		double parseMs = 0, waitMs = 0;
		size_t sLines = 0, lLines = 0;
		try
		{
			while (true)
			{
				std::shared_ptr<Chunk> chunk;
				{
					const auto a = Clock::now();
					std::unique_lock<std::mutex> lock(qMutex);
					qChanged.wait(lock, [&]() { return !queue.empty() || producerDone; });
					waitMs += ms(a, Clock::now());
					if (queue.empty())
					{
						if (producerError) std::rethrow_exception(producerError);
						break;
					}
					chunk = queue.front();
					queue.pop_front();
					qChanged.notify_all();
				}
				const auto a = Clock::now();
				allTasks.emplace_back();
				ChunkTasks& chunkTasks = allTasks.back();
				const char* p = chunk->data.get();
				const char* const end = p + chunk->size;
				try
				{
					while (p < end)
					{
						const char* nl = static_cast<const char*>(memchr(p, '\n', (size_t)(end - p)));
						const char* lineEnd = nl ? nl : end;
						const char* line = p;
						p = nl ? nl + 1 : end;
						if (lineEnd == line) continue;
						if (line[0] != 'S' && line[0] != 'L') continue;
						if (line[0] == 'S')
						{
							sLines++;
							Tokens sstr { line, lineEnd };
							std::string idstr;
							std::string dummy;
							dummy = sstr.next();
							assert(dummy == "S");
							idstr = sstr.next();
							size_t id = getNameId(nameMapping, idstr, result.nodes, result.originalNodeName);
							const char* seq = sstr.p;
							while (seq < lineEnd && isSpace(*seq)) seq++;
							const bool star = seq < lineEnd && *seq == '*' && (seq + 1 == lineEnd || isSpace(seq[1]));
							if (star) throw CommonUtils::InvalidGraphException { std::string { "Nodes without sequence (*) are not currently supported (nodeid " + idstr + ")" } };
							const bool nonEmptySequence = seq < lineEnd;
							assert(nonEmptySequence);
							chunkTasks.tasks.push_back(Task { id, seq, lineEnd, DNAString(), nullptr });
						}
						else
						{
							lLines++;
							parseEdge(line, lineEnd, nameMapping, result);
						}
					}
				}
				catch (...)
				{
					// This chunk's sequences before the failing line are not encoded yet (they go to the encoders only after the
					// whole chunk is parsed). Encode them here so that an invalid sequence on an earlier line still wins, as in
					// upstream file order. Found by the independent G5 review (runs/gpu-verify/g5g6-review).
					for (auto& task : chunkTasks.tasks) encode(task);
					throw;
				}
				// Hand the chunk's sequences to the encoders in batches of about 1 MiB of text.
				std::vector<Task>& tasks = chunkTasks.tasks;
				size_t begin = 0;
				std::vector<Batch> newBatches;
				while (begin < tasks.size())
				{
					size_t bytes = 0, stop = begin;
					while (stop < tasks.size() && (bytes < (1 << 20) || stop == begin)) { bytes += (size_t)(tasks[stop].lineEnd - tasks[stop].seq); stop++; }
					newBatches.push_back(Batch { chunk, tasks.data() + begin, stop - begin });
					begin = stop;
				}
				{
					std::lock_guard<std::mutex> lock(bMutex);
					for (auto& b : newBatches) batches.push_back(b);
					pendingBatches += newBatches.size();
					bChanged.notify_all();
				}
				parseMs += ms(a, Clock::now());
			}
		}
		catch (...)
		{
			// Errors keep upstream's file order: a sequence error on an earlier line wins.
			waitEncoders();
			std::exception_ptr earlier = firstTaskError();
			stopAll();
			producer.join();
			if (earlier) std::rethrow_exception(earlier);
			throw;
		}
		const auto tParsed = Clock::now();
		waitEncoders();
		const auto tEncoded = Clock::now();
		stopAll();
		producer.join();
		if (std::exception_ptr error = firstTaskError()) std::rethrow_exception(error);
		size_t taskCount = 0;
		for (auto& chunkTasks : allTasks)
		{
			for (auto& task : chunkTasks.tasks) { if (result.nodes[task.id].size() == 0) result.nodes[task.id] = std::move(task.dna); taskCount++; }
			chunkTasks.tasks.clear();
			chunkTasks.tasks.shrink_to_fit();
		}
		allTasks.clear();
		const auto tMoved = Clock::now();
		finish(result);
		const auto tEnd = Clock::now();
		fprintf(stderr, "GFALOADFAST file=%s gzip=%d threads=%zu encoders=%zu bytes=%zu chunks=%zu s_lines=%zu l_lines=%zu nodes=%zu edges=%zu inflate_ms=%.1f parse_ms=%.1f queue_wait_ms=%.1f encode_tail_ms=%.1f move_ms=%.1f finish_ms=%.1f total_ms=%.1f\n",
			filename.c_str(), gzip ? 1 : 0, threadCount, encoders, totalBytes, chunkCount, sLines, lLines, result.nodes.size(), result.edges.size(),
			inflateMs, parseMs, waitMs, ms(tParsed, tEncoded), ms(tEncoded, tMoved), ms(tMoved, tEnd), ms(t0, tEnd));
		return result;
	}

	// ---------------------------------------------------------------- verification
	static bool sameDna(const DNAString& a, const DNAString& b)
	{
		return a.size() == b.size() && a.GaRawStorage() == b.GaRawStorage() && (a.size() == 0 || a.GaRawLastCharOffset() == b.GaRawLastCharOffset());
	}
	static void compare(const GfaGraph& fast, const GfaGraph& ref)
	{
		std::string fail;
		if (fast.nodes.size() != ref.nodes.size()) fail = "nodes.size";
		else if (fast.originalNodeName != ref.originalNodeName) fail = "originalNodeName";
		else if (fast.edges != ref.edges) fail = "edges";
		else
		{
			for (size_t i = 0; i < ref.nodes.size(); i++)
			{
				if (!sameDna(fast.nodes[i], ref.nodes[i])) { fail = "node " + std::to_string(i); break; }
			}
		}
		size_t bp = 0;
		for (const auto& n : ref.nodes) bp += n.size();
		fprintf(stderr, "GFALOADVERIFY result=%s nodes=%zu edges=%zu bp=%zu%s%s\n", fail.empty() ? "OK" : "FAIL", ref.nodes.size(), ref.edges.size(), bp,
			fail.empty() ? "" : " first=", fail.c_str());
	}

	// ---------------------------------------------------------------- entry point (replaces GfaGraph::LoadFromFile)
	static GfaGraph load(const std::string& filename)
	{
		if (mode() == Original) return GfaGraph::LoadFromFile(filename);
		// Same suffix checks as upstream LoadFromFile.
		bool gzName = filename.substr(filename.size()-3) == ".gz";
		if (gzName) assert(filename.substr(filename.size()-7) == ".gfa.gz");
		else assert(filename.substr(filename.size()-4) == ".gfa");
		int fd = open(filename.c_str(), O_RDONLY);
		if (fd < 0)
		{
			fprintf(stderr, "GFALOADFAST fallback=open\n");
			return GfaGraph::LoadFromFile(filename);
		}
		bool gzip = false;
		if (gzName)
		{
			// zstr auto-detect: gzip magic -> inflate, zlib header -> inflate (not handled here), anything else -> text.
			unsigned char magic[2] = { 0, 0 };
			ssize_t got = pread(fd, magic, 2, 0);
			const bool isGzip = got == 2 && magic[0] == 0x1F && magic[1] == 0x8B;
			const bool isZlib = got == 2 && magic[0] == 0x78 && (magic[1] == 0x01 || magic[1] == 0x9C || magic[1] == 0xDA);
			if (isZlib)
			{
				close(fd);
				fprintf(stderr, "GFALOADFAST fallback=zlib\n");
				return GfaGraph::LoadFromFile(filename);
			}
			gzip = isGzip;
		}
		GfaGraph fast = loadFast(filename, fd, gzip);
		if (verify())
		{
			GfaGraph ref = GfaGraph::LoadFromFile(filename);
			compare(fast, ref);
		}
		return fast;
	}
};

#endif
