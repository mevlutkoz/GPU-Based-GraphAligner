#include "GpuDp.h"
#include "GaDpKernel.cuh"
#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <mutex>
#include <stdexcept>
#include <string>
#include <thread>

namespace gadpu {
using namespace gadp;
#define CK(x) do { const cudaError_t e = (x); if (e != cudaSuccess) throw std::runtime_error(std::string(#x) + ": " + cudaGetErrorString(e)); } while (0)
namespace {
constexpr uint32_t JobSlots = 4096, SliceSlots = 1 << 20, SeedSlots = 1 << 24, OutSlices = 1 << 16, OutRecords = 3u << 20;
static_assert(OutRecords >= 1u << 14, "one slice must fit into an empty output buffer");
static_assert(sizeof(SliceIn) == sizeof(Slice), "same layout");
struct Request { const JobIn* in; std::vector<SliceOut>* out; uint32_t received = 0; bool over = false, ok = false; std::condition_variable done; };
using Clock = std::chrono::steady_clock;
double since(Clock::time_point t) { return std::chrono::duration<double, std::milli>(Clock::now() - t).count(); }

struct Server {
	std::mutex lock; std::condition_variable work; std::deque<Request*> waiting; bool stopping = false;
	std::atomic<uint32_t> reserved { 0 };
	std::atomic<bool> dead { false };
	const long long kernelBudget = std::getenv("GA_DP_KERNEL_MS") ? std::min(300, std::max(10, atoi(std::getenv("GA_DP_KERNEL_MS")))) : 120; // the display needs the card too
	const long long failAt = std::getenv("GA_DP_FAIL_AT") ? atoll(std::getenv("GA_DP_FAIL_AT")) : -1; // tests: pretend a CUDA error in this kernel
	uint32_t lanes = 0, max = 0;
	std::vector<void*> memory;
	Data data {}; char* lane = nullptr; size_t laneSize = 0; LaneState* states = nullptr; Totals* totals = nullptr;
	Output out[2]; uint32_t* hostNode = nullptr; Record* hostRecord = nullptr; OutSlice* hostSlice = nullptr;
	const Sizes z { 1 << 14, 1 << 15, 1 << 15 };
	// ring buffers of the inputs; positions only grow, a place is reused when every older job is finished
	Request* slot[JobSlots] {}; uint32_t first = 0, next = 0; uint64_t slicesUsed = 0, seedsUsed = 0, slicesFree = 0, seedsFree = 0;
	unsigned long long records = 0, kernels = 0, jobs = 0, failed = 0; double kernelMs = 0, copyMs = 0, worst = 0, clock = 1;
	std::thread thread;

	template <class T> T* device(size_t n) { void* p = nullptr; if (cudaMalloc(&p, std::max<size_t>(n, 1) * sizeof(T)) != cudaSuccess) return nullptr; memory.push_back(p); return (T*)p; }
	template <class T> bool upload(const T*& to, const std::vector<T>& v) { T* p = device<T>(v.size()); if (!p) return false; to = p; return cudaMemcpy(p, v.data(), v.size() * sizeof(T), cudaMemcpyHostToDevice) == cudaSuccess; }
	template <class T> void send(const T* to, const T* from, size_t n) { if (n) CK(cudaMemcpy((void*)to, from, n * sizeof(T), cudaMemcpyHostToDevice)); }

	// A job is put in one piece; wrap to the start of the ring if the end is too short. The device is idle.
	static bool place(uint64_t& used, uint64_t freed, uint64_t capacity, uint64_t n, uint64_t& at)
	{
		uint64_t start = used;
		if (start % capacity + n > capacity) start += capacity - start % capacity;
		if (start + n - freed > capacity) return false;
		at = start; used = start + n;
		return true;
	}
	bool admit(Request* r)
	{
		if (next - first >= JobSlots) return false;
		const JobIn& in = *r->in;
		uint64_t s, e; const uint64_t before = slicesUsed;
		if (!place(slicesUsed, slicesFree, SliceSlots, in.slices.size(), s)) return false;
		if (!place(seedsUsed, seedsFree, SeedSlots, in.seeds.size(), e)) { slicesUsed = before; return false; }
		std::vector<Slice> slices(in.slices.size());
		std::memcpy((void*)slices.data(), in.slices.data(), slices.size() * sizeof(Slice));
		for (auto& x : slices) x.seeds += e % SeedSlots;
		send(data.slices + s % SliceSlots, slices.data(), slices.size());
		send(data.seeds + e % SeedSlots, in.seeds.data(), in.seeds.size());
		const Job j { (uint32_t)(s % SliceSlots), (uint32_t)slices.size(), in.errorCost, in.xdrop };
		send(data.jobs + next % JobSlots, &j, 1);
		CK(cudaMemset(data.status + next % JobSlots, Pending, 1));
		r->out->clear(); r->out->resize(slices.size());
		sliceEnd[next % JobSlots] = slicesUsed; seedEnd[next % JobSlots] = seedsUsed;
		slot[next % JobSlots] = r;
		next++;
		return true;
	}
	uint64_t sliceEnd[JobSlots] {}, seedEnd[JobSlots] {};

	void finish(uint32_t id, bool ok)
	{
		Request* r = slot[id % JobSlots];
		slot[id % JobSlots] = nullptr;
		jobs++; failed += !ok;
		while (first != next && slot[first % JobSlots] == nullptr) { slicesFree = sliceEnd[first % JobSlots]; seedsFree = seedEnd[first % JobSlots]; first++; }
		std::lock_guard<std::mutex> g(lock);
		r->ok = ok; r->over = true;
		r->done.notify_one();
	}

	void loop()
	{
		try { serve(); }
		catch (const std::exception& e)
		{
			fprintf(stderr, "GPUDP error, remaining jobs go to the CPU: %s\n", e.what());
			std::lock_guard<std::mutex> g(lock);
			dead = true;
			for (Request*& r : slot) if (r) { waiting.push_back(r); r = nullptr; }
			for (Request* r : waiting) { r->ok = false; r->over = true; failed++; r->done.notify_one(); }
			waiting.clear();
		}
	}

	void serve()
	{
		CK(cudaSetDevice(0));
		cudaStream_t compute, copy; CK(cudaStreamCreate(&compute)); CK(cudaStreamCreate(&copy));
		cudaEvent_t ended; CK(cudaEventCreateWithFlags(&ended, cudaEventBlockingSync | cudaEventDisableTiming));
		cudaEvent_t copied; CK(cudaEventCreateWithFlags(&copied, cudaEventBlockingSync | cudaEventDisableTiming));
		cudaDeviceProp prop; CK(cudaGetDeviceProperties(&prop, 0)); clock = prop.clockRate;
		std::vector<uint8_t> status(JobSlots);
		unsigned long long used = 0; // of the buffer that is read while the next kernel runs
		uint32_t known = 0;          // jobs that existed when that buffer was written
		int side = 0;
		for (;;)
		{
			{
				std::unique_lock<std::mutex> g(lock);
				if (first == next) work.wait(g, [&] { return stopping || !waiting.empty(); });
				if (first == next && waiting.empty()) break;
				while (!waiting.empty() && admit(waiting.front())) waiting.pop_front();
			}
			if ((long long)kernels == failAt) throw std::runtime_error("GA_DP_FAIL_AT");
			const auto t = Clock::now();
			Data d = data; d.total = next; d.out = out[side];
			CK(cudaMemsetAsync(d.out.used, 0, 8, compute));
			gadp::run<0><<<lanes, 32, 0, compute>>>(d, lane, laneSize, z, states, totals, (long long)prop.clockRate * kernelBudget);
			CK(cudaGetLastError());
			CK(cudaEventRecord(ended, compute));
			receive(side ^ 1, used, status, known, copy, copied);
			CK(cudaEventSynchronize(ended));
			const double ms = since(t);
			kernelMs += ms; worst = std::max(worst, ms); kernels++;
			CK(cudaMemcpy(&used, out[side].used, 8, cudaMemcpyDeviceToHost));
			CK(cudaMemcpy(status.data(), data.status, JobSlots, cudaMemcpyDeviceToHost));
			known = next;
			side ^= 1;
		}
		CK(cudaEventDestroy(ended)); CK(cudaEventDestroy(copied)); CK(cudaStreamDestroy(compute)); CK(cudaStreamDestroy(copy));
	}

	void receive(int from, unsigned long long used, const std::vector<uint8_t>& status, uint32_t known, cudaStream_t copy, cudaEvent_t copied)
	{
		const size_t slices = used >> 40, n = used & 0xffffffffffULL;
		const auto t = Clock::now();
		if (slices)
		{
			CK(cudaMemcpyAsync(hostSlice, out[from].slices, slices * sizeof(OutSlice), cudaMemcpyDeviceToHost, copy));
			if (n) { CK(cudaMemcpyAsync(hostNode, out[from].node, n * 4, cudaMemcpyDeviceToHost, copy)); CK(cudaMemcpyAsync(hostRecord, out[from].record, n * sizeof(Record), cudaMemcpyDeviceToHost, copy)); }
			CK(cudaEventRecord(copied, copy)); CK(cudaEventSynchronize(copied));
			records += n;
		}
		copyMs += since(t);
		std::vector<uint32_t> complete;
		for (size_t i = 0; i < slices; i++)
		{
			const OutSlice& o = hostSlice[i];
			Request* r = slot[o.job % JobSlots];
			if (!r || o.job - first >= next - first || o.slice >= r->out->size()) throw std::runtime_error("output of an unknown job");
			SliceOut& to = (*r->out)[o.slice];
			to.r = o.r;
			to.node.assign(hostNode + o.first, hostNode + o.first + o.r.nodes);
			to.record.assign(hostRecord + o.first, hostRecord + o.first + o.r.nodes);
			if (++r->received == r->out->size()) complete.push_back(o.job);
		}
		// every slice before a failing one was written before the failure, so nothing of a failed job can arrive later
		for (uint32_t id = first; id != known; id++) if (slot[id % JobSlots] && status[id % JobSlots] > Done) { complete.push_back(id); failedIds.push_back(id); }
		for (uint32_t id : complete) { const bool bad = std::find(failedIds.begin(), failedIds.end(), id) != failedIds.end(); finish(id, !bad); }
		failedIds.clear();
	}
	std::vector<uint32_t> failedIds;
};
std::atomic<Server*> server { nullptr };
}

bool enabled() { return server.load() != nullptr; }

static bool startUnchecked(const GraphArrays& g, uint32_t lanes)
{
	const auto t = Clock::now();
	if (cudaSetDevice(0) != cudaSuccess) return false;
	auto s = new Server;
	const auto fail = [&](const char* why) { fprintf(stderr, "GPUDP not used: %s\n", why); for (void* p : s->memory) cudaFree(p); cudaFreeHost(s->hostNode); cudaFreeHost(s->hostRecord); cudaFreeHost(s->hostSlice); delete s; return false; };
	Data& d = s->data;
	d.g.firstAmbiguous = g.firstAmbiguous;
	if (!s->upload(d.g.bases, g.bases) || !s->upload(d.g.component, g.component) || !s->upload(d.g.onlyIn, g.onlyIn) || !s->upload(d.g.outFirst, g.outFirst) || !s->upload(d.g.out, g.out) || !s->upload(d.g.length, g.length) || !s->upload(d.g.ambiguous, g.ambiguous))
		return fail("the graph does not fit");
	d.jobCount = d.statusCount = JobSlots;
	d.jobs = s->device<Job>(JobSlots); d.slices = s->device<Slice>(SliceSlots); d.seeds = s->device<uint32_t>(SeedSlots); d.status = s->device<uint8_t>(JobSlots); s->totals = s->device<Totals>(1);
	for (Output& o : s->out) { o = { s->device<uint32_t>(OutRecords), s->device<Record>(OutRecords), s->device<OutSlice>(OutSlices), s->device<unsigned long long>(1), OutRecords, OutSlices }; if (!o.node || !o.record || !o.slices || !o.used) return fail("no room for the output"); }
	if (!d.jobs || !d.slices || !d.seeds || !d.status || !s->totals) return fail("no room for the inputs");
	s->laneSize = (laneBytes(s->z) + 255) & ~(size_t)255;
	size_t free = 0, total = 0;
	if (cudaMemGetInfo(&free, &total) != cudaSuccess) return fail("cudaMemGetInfo");
	const size_t keep = 300u << 20; // the display uses the same card
	const uint32_t fit = free > keep ? (free - keep) / s->laneSize : 0;
	s->lanes = std::min(lanes, fit);
	if (s->lanes < 32) return fail("no room for the lanes");
	s->lane = s->device<char>(s->laneSize * s->lanes); s->states = s->device<LaneState>(s->lanes);
	if (!s->lane || !s->states) return fail("no room for the lanes");
	std::vector<LaneState> init(s->lanes); for (auto& x : init) { x = {}; x.slice = 0xffffffffu; }
	CK(cudaMemset(s->lane, 0, s->laneSize * s->lanes)); CK(cudaMemset(s->totals, 0, sizeof(Totals))); CK(cudaMemset(d.status, 0, JobSlots));
	CK(cudaMemcpy(s->states, init.data(), init.size() * sizeof(LaneState), cudaMemcpyHostToDevice));
	if (cudaMallocHost(&s->hostNode, (size_t)OutRecords * 4) != cudaSuccess || cudaMallocHost(&s->hostRecord, OutRecords * sizeof(Record)) != cudaSuccess || cudaMallocHost(&s->hostSlice, OutSlices * sizeof(OutSlice)) != cudaSuccess) return fail("no pinned memory");
	s->max = limit(s->lanes);
	s->thread = std::thread([s] { s->loop(); });
	server = s;
	fprintf(stderr, "GPUDP start lanes=%u requested=%u lane_mib=%.1f vram_free_before_lanes_mib=%zu start_ms=%.1f\n", s->lanes, lanes, s->laneSize / 1048576.0, free >> 20, since(t));
	return true;
}

bool start(const GraphArrays& g, uint32_t lanes)
{
	try { return startUnchecked(g, lanes); }
	catch (const std::exception& e) { fprintf(stderr, "GPUDP not used: %s\n", e.what()); return false; }
}

bool reserve()
{
	Server* s = server;
	if (!s || s->dead) return false;
	uint32_t n = s->reserved.load();
	while (n < s->max) if (s->reserved.compare_exchange_weak(n, n + 1)) return true;
	return false;
}

bool run(const JobIn& in, std::vector<SliceOut>& out)
{
	Server& s = *server.load();
	Request r; r.in = &in; r.out = &out;
	if (in.slices.empty() || in.slices.size() > SliceSlots / 4 || in.seeds.size() > SeedSlots / 4) { s.reserved--; return false; }
	{
		std::unique_lock<std::mutex> g(s.lock);
		if (s.dead) { s.reserved--; return false; }
		s.waiting.push_back(&r);
		s.work.notify_one();
		r.done.wait(g, [&] { return r.over; });
	}
	s.reserved--;
	return r.ok;
}

void stop()
{
	if (!server) return;
	Server* s = server;
	{ std::lock_guard<std::mutex> g(s->lock); s->stopping = true; s->work.notify_one(); }
	s->thread.join();
	Totals t {}; if (cudaMemcpy(&t, s->totals, sizeof t, cudaMemcpyDeviceToHost) != cudaSuccess) t = {};
	fprintf(stderr, "GPUDP jobs=%llu failed=%llu slices=%llu visits=%llu hits=%llu waves=%llu records=%llu kernels=%llu busy_lanes=%.3f kernel_ms=%.1f longest_kernel_ms=%.1f copy_ms=%.1f max_slots=%u max_edges=%u\n",
		s->jobs, s->failed, t.slices, t.visits, t.hits, t.waves, s->records, s->kernels, s->kernelMs > 0 ? (t.cycles[0] + t.cycles[1] + t.cycles[2] + t.cycles[3]) / (s->clock * s->kernelMs * s->lanes) : 0.0, s->kernelMs, s->worst, s->copyMs, t.maxSlots, t.maxEdges);
	for (void* p : s->memory) cudaFree(p);
	cudaFreeHost(s->hostNode); cudaFreeHost(s->hostRecord); cudaFreeHost(s->hostSlice);
	server = nullptr;
	delete s;
}
}
