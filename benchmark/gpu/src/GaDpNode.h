#pragma once
// G9: node calculation of the banded bit-vector DP for host and device. Port of calculateNodeInner<AllowEarlyLeave=true>
// (GraphAlignerBitvectorCommon.h) and WordSlice.h with 32-bit scores; non-ambiguous nodes of at most 64 bases.
#include <climits>
#include <cstdint>
#if defined(__AVX2__) && !defined(__CUDACC__)
#include <immintrin.h>
#endif

#ifdef __CUDACC__
#define GA_HD __host__ __device__ __forceinline__
#else
#define GA_HD inline __attribute__((always_inline))
#endif

namespace gadp {
constexpr int32_t NoScore = INT32_MAX;
constexpr uint64_t Ones = ~0ULL, Top = 1ULL << 63;

GA_HD int popc(uint64_t x)
{
#ifdef __CUDA_ARCH__
	return __popcll(x);
#else
	return __builtin_popcountll(x);
#endif
}

struct WS { uint64_t VP, VN; int32_t end; };
struct Edge { WS in; uint32_t skipFirst, force; };
struct State { WS start, stop; uint64_t HP, HN; uint32_t exists; };
struct Input {
	uint64_t bases[2], eq[4];
	State own, previous; // own: this slice's stored state; previous: the previous slice's item
	WS extra;            // extra.end == NoScore: none
	int32_t seqOffset, errorCost, length;
	uint32_t singleInBand; // exactly one in-neighbor and it is in the previous band
	uint32_t edges;
};
struct Result { int32_t minScore, minOffset, maxX, columns; };

GA_HD int32_t before(const WS& s) { return s.end - popc(s.VP) + popc(s.VN); }
GA_HD uint64_t lowest(uint64_t x) { return x & (0 - x); }
GA_HD bool same(const WS& a, const WS& b) { return a.VP == b.VP && a.VN == b.VN && a.end == b.end; }

GA_HD void differenceMasks(uint64_t lVP, uint64_t lVN, uint64_t rVP, uint64_t rVN, int32_t difference, uint64_t& leftSmaller, uint64_t& rightSmaller)
{
	// difference = right - left >= 0 (callers order the operands)
	leftSmaller = rightSmaller = 0;
	const uint64_t p = ~(lVP & rVP), n = ~(lVN & rVN);
	lVP &= p; rVP &= p; lVN &= n; rVN &= n;
	uint64_t twoSmaller = lVN & rVP, twoBigger = rVN & lVP;
	uint64_t smaller = rVP | lVN, bigger = lVP | rVN;
	if (difference > 0)
	{
		for (int32_t i = 1; i < difference; i++)
		{
			const uint64_t b = lowest(bigger);
			bigger ^= ~twoBigger & b;
			twoBigger &= ~b;
			if (bigger == 0) { leftSmaller = Ones; return; }
		}
		const uint64_t b = lowest(bigger);
		leftSmaller |= b - 1;
		bigger ^= ~twoBigger & b;
		twoBigger &= ~b;
	}
	for (int i = 0; i < 64; i++)
	{
		if (smaller == 0) { if (bigger != 0) rightSmaller |= 0 - lowest(bigger); break; }
		if (bigger == 0) { leftSmaller |= 0 - lowest(smaller); break; }
		const uint64_t b = lowest(bigger), s = lowest(smaller);
		if (b > s)
		{
			leftSmaller |= b - s;
			smaller ^= s & ~twoSmaller;
			twoSmaller &= ~s;
			bigger ^= b & ~twoBigger;
			twoBigger &= ~b;
		}
		else
		{
			rightSmaller |= s - b;
			bigger ^= b & ~twoBigger;
			twoBigger &= ~b;
			smaller ^= s & ~twoSmaller;
			twoSmaller &= ~s;
		}
	}
}

#if defined(__AVX2__) && !defined(__CUDACC__)
// One byte per row (0xff where the bit is set) for 32 rows.
GA_HD __m256i rowBytes(uint32_t w)
{
	const __m256i spread = _mm256_setr_epi8(0,0,0,0,0,0,0,0,1,1,1,1,1,1,1,1,2,2,2,2,2,2,2,2,3,3,3,3,3,3,3,3);
	const __m256i bit = _mm256_set1_epi64x(0x8040201008040201LL);
	return _mm256_cmpeq_epi8(_mm256_and_si256(_mm256_shuffle_epi8(_mm256_set1_epi32((int)w), spread), bit), bit);
}

// Same masks as differenceMasks: right - left of all 64 rows at once by byte prefix sums. False if a row could leave int8.
GA_HD bool differenceMasksWide(const WS& l, const WS& r, int32_t difference, uint64_t& leftSmaller, uint64_t& rightSmaller)
{
	const int down = popc(l.VP) + popc(r.VN), up = popc(r.VP) + popc(l.VN);
	if (difference > down) { leftSmaller = Ones; rightSmaller = 0; return true; }
	if (difference + up > 127 || difference - down < -128) return false;
	leftSmaller = rightSmaller = 0;
	int base = difference;
	for (int w = 0; w < 64; w += 32)
	{
		const uint32_t lp = l.VP >> w, ln = l.VN >> w, rp = r.VP >> w, rn = r.VN >> w;
		__m256i d = _mm256_sub_epi8(_mm256_add_epi8(rowBytes(lp), rowBytes(rn)), _mm256_add_epi8(rowBytes(rp), rowBytes(ln)));
		d = _mm256_add_epi8(d, _mm256_slli_si256(d, 1));
		d = _mm256_add_epi8(d, _mm256_slli_si256(d, 2));
		d = _mm256_add_epi8(d, _mm256_slli_si256(d, 4));
		d = _mm256_add_epi8(d, _mm256_slli_si256(d, 8));
		const int half = base + popc(rp & 0xffff) + popc(ln & 0xffff) - popc(lp & 0xffff) - popc(rn & 0xffff);
		d = _mm256_add_epi8(d, _mm256_setr_m128i(_mm_set1_epi8((char)base), _mm_set1_epi8((char)half)));
		leftSmaller |= (uint64_t)(uint32_t)_mm256_movemask_epi8(_mm256_cmpgt_epi8(d, _mm256_setzero_si256())) << w;
		rightSmaller |= (uint64_t)(uint32_t)_mm256_movemask_epi8(d) << w;
		base += popc(rp) + popc(ln) - popc(lp) - popc(rn);
	}
	return true;
}
#endif

template <bool Wide>
GA_HD WS merge(WS left, WS right)
{
	int32_t l = before(left), r = before(right);
	if (l > r) { const WS t = left; left = right; right = t; const int32_t v = l; l = r; r = v; }
	uint64_t ls, rs;
#if defined(__AVX2__) && !defined(__CUDACC__)
	if (!Wide || !differenceMasksWide(left, right, r - l, ls, rs))
#endif
	differenceMasks(left.VP, left.VN, right.VP, right.VN, r - l, ls, rs);
	const uint64_t mask = (rs | ((ls | rs) - (rs << 1))) & ~ls;
	const uint64_t leftReduction = ls & (rs << 1);
	uint64_t rightReduction = rs & (ls << 1);
	if ((rs & 1) && l < r) rightReduction |= 1;
	left.VN &= ~leftReduction;
	right.VN &= ~rightReduction;
	return { (left.VP & ~mask) | (right.VP & mask), (left.VN & ~mask) | (right.VN & mask), left.end < right.end ? left.end : right.end };
}

GA_HD WS nextColumn(uint64_t Eq, WS s, uint64_t hinP, uint64_t hinN, uint64_t& Ph, uint64_t& Mh)
{
	const uint64_t Xv = Eq | s.VN;
	Eq |= hinN;
	const uint64_t Xh = (((Eq & s.VP) + s.VP) ^ s.VP) | Eq;
	Ph = s.VN | ~(Xh | s.VP);
	Mh = s.VP & Xh;
	const uint64_t m = (Mh << 1) | hinN, p = (Ph << 1) | hinP;
	return { m | ~(Xv | p), p & Xv, s.end - (int32_t)(Mh >> 63) + (int32_t)(Ph >> 63) };
}

GA_HD uint64_t xCandidates(const WS& s, uint64_t extraMask)
{
	const uint64_t c = ~s.VP, d = c - s.VP;
	uint64_t m = (s.VP & d) >> 1;
	m |= Top & (c | ~d) & ~s.VP;
	return (m & extraMask) | 1 | Top;
}

#if defined(__AVX2__) && !defined(__CUDACC__)
// max over the candidate rows k of 100 * (k + 1) - cost * (score[k] - score before the word); needs cost <= 400 (int16).
GA_HD int32_t maxXWide(const WS& s, uint64_t c, int32_t cost)
{
	const auto half = [&](uint32_t p, uint32_t n, uint32_t cand, int base, int row) {
		__m256i d = _mm256_sub_epi8(rowBytes(n), rowBytes(p));
		d = _mm256_add_epi8(d, _mm256_slli_si256(d, 1));
		d = _mm256_add_epi8(d, _mm256_slli_si256(d, 2));
		d = _mm256_add_epi8(d, _mm256_slli_si256(d, 4));
		d = _mm256_add_epi8(d, _mm256_slli_si256(d, 8));
		const int mid = base + popc(p & 0xffff) - popc(n & 0xffff);
		const __m256i m = rowBytes(cand);
		const __m256i ramp = _mm256_setr_epi16(100,200,300,400,500,600,700,800,900,1000,1100,1200,1300,1400,1500,1600);
		const auto value = [&](__m128i sum, __m128i keep, int b, int r) {
			const __m256i t = _mm256_mullo_epi16(_mm256_add_epi16(_mm256_cvtepi8_epi16(sum), _mm256_set1_epi16((short)b)), _mm256_set1_epi16((short)cost));
			return _mm256_blendv_epi8(_mm256_set1_epi16(SHRT_MIN), _mm256_sub_epi16(_mm256_add_epi16(ramp, _mm256_set1_epi16((short)(r * 100))), t), _mm256_cvtepi8_epi16(keep));
		};
		return _mm256_max_epi16(value(_mm256_castsi256_si128(d), _mm256_castsi256_si128(m), base, row), value(_mm256_extracti128_si256(d, 1), _mm256_extracti128_si256(m, 1), mid, row + 16));
	};
	const __m256i best = _mm256_max_epi16(half((uint32_t)s.VP, (uint32_t)s.VN, (uint32_t)c, 0, 0),
		half((uint32_t)(s.VP >> 32), (uint32_t)(s.VN >> 32), (uint32_t)(c >> 32), popc(s.VP & 0xffffffffULL) - popc(s.VN & 0xffffffffULL), 32));
	const __m128i b = _mm_max_epi16(_mm256_castsi256_si128(best), _mm256_extracti128_si256(best, 1));
	// minpos finds the unsigned minimum; map max(signed) to it
	const __m128i u = _mm_minpos_epu16(_mm_xor_si128(b, _mm_set1_epi16(0x7fff)));
	return (int16_t)(_mm_cvtsi128_si32(u) ^ 0x7fff);
}
#endif

// XMode 0: upstream loop; 1: running scan over the candidates; 2: AVX2, all 64 rows at once. Same value in every mode.
template <int XMode>
GA_HD int32_t maxX(const WS& s, int32_t seqOffset, int32_t cost, uint64_t extraMask)
{
	uint64_t c = xCandidates(s, extraMask);
	const int32_t zero = seqOffset * 100 - before(s) * cost;
#if defined(__AVX2__) && !defined(__CUDACC__)
	if constexpr (XMode == 2)
	{
		if (cost <= 400) return zero + maxXWide(s, c, cost);
	}
#endif
	int32_t best = INT32_MIN;
	if constexpr (XMode == 0)
	{
		while (c != 0)
		{
			const uint64_t m = c ^ (c - 1);
			const int32_t v = popc(m) * 100 - (popc(s.VP & m) - popc(s.VN & m)) * cost;
			if (v > best) best = v;
			c &= ~m;
		}
	}
	else
	{
		do
		{
			const uint64_t m = c ^ (c - 1);
			const int32_t v = popc(m) * 100 + (popc(s.VN & m) - popc(s.VP & m)) * cost;
			best = v > best ? v : best;
			c &= c - 1;
		} while (c != 0);
	}
	return best + zero;
}

// ambiguous: positions of the node that match A, C, G, T; only read with Ambiguous
template <bool Ambiguous> GA_HD uint64_t eqAt(const Input& in, const uint64_t* ambiguous, int pos)
{
	if constexpr (!Ambiguous) return in.eq[(in.bases[pos >> 5] >> ((pos & 31) * 2)) & 3];
	uint64_t r = 0;
	for (int b = 0; b < 4; b++) r |= in.eq[b] & (0 - ((ambiguous[b] >> pos) & 1));
	return r;
}

// edges[e] is read once per e, in increasing order.
template <int XMode, bool Wide = false, bool Ambiguous = false, class Edges>
GA_HD Result calculateNode(const Input& in, State& own, const Edges& edges, const uint64_t* ambiguous = nullptr)
{
	const State& prev = in.previous;
	const bool hasExtra = in.extra.end != NoScore;
	const int32_t extraBefore = hasExtra ? before(in.extra) : NoScore;
	Result result { NoScore, 0, INT32_MIN, 0 };
	WS ws {};
	bool hasWs = false, skipless = false, force = false;
	uint64_t Ph, Mh;
	const int32_t hin = prev.exists && prev.start.end < extraBefore ? prev.start.end : extraBefore;
	for (uint32_t e = 0; e < in.edges; e++)
	{
		result.columns++;
		const Edge& edge = edges[e];
		force |= edge.force != 0;
		WS add = edge.in;
		if (!edge.skipFirst)
		{
			skipless = true;
			const int32_t b = before(add);
			add = nextColumn(eqAt<Ambiguous>(in, ambiguous, 0), add, hin > b, hin < b, Ph, Mh);
			if (!prev.exists || before(add) < prev.start.end) { add.VP &= ~1ULL; add.VN |= 1; }
		}
		ws = hasWs ? merge<Wide>(ws, add) : add;
		hasWs = true;
	}
	if (hasExtra) ws = merge<Wide>(ws, in.extra);
	result.minScore = ws.end;
	result.maxX = maxX<XMode>(ws, in.seqOffset, in.errorCost, Ones);

	if (!force && own.exists)
	{
		if (skipless && in.singleInBand)
		{
			if (ws.end > own.start.end) return result;
			if (ws.end == own.start.end)
			{
				const uint64_t newBigger = (ws.VP & ~own.start.VP) | (own.start.VN & ~ws.VN);
				const uint64_t oldBigger = (own.start.VP & ~ws.VP) | (ws.VN & ~own.start.VN);
				if (oldBigger > newBigger || (newBigger == 0 && oldBigger == 0)) return result;
			}
		}
		else
		{
			const WS test = merge<Wide>(ws, own.start);
			// upstream compares VP with the stored VN here (GraphAlignerBitvectorCommon.h:1411); kept
			if (test.end == own.start.end && test.VP == own.start.VP && test.VP == own.start.VN) return result;
			ws = test;
		}
	}
	if (prev.exists && before(ws) > prev.start.end) ws = merge<Wide>(ws, WS { Ones, 0, prev.start.end + 64 });

	own.HP = own.HN = 0;
	uint64_t forceMask = 0, HP = prev.HP, HN = prev.HN;
	if (prev.exists)
	{
		int32_t score = before(ws), compare = prev.start.end;
		if (hasExtra)
		{
			if (extraBefore < score) score = extraBefore;
			if (score < compare) forceMask |= 1;
			int32_t adjusted = score < compare ? score : compare;
			for (int k = 1; k < 64 && k < in.length; k++)
			{
				const uint64_t bit = 1ULL << k;
				compare += (int32_t)((HP >> k) & 1) - (int32_t)((HN >> k) & 1);
				if (score < extraBefore) score++;
				if (score < compare) forceMask |= bit;
				const int32_t now = compare < score ? compare : score;
				if (now == adjusted - 1) { HN |= bit; HP &= ~bit; }
				else if (now == adjusted) { HP &= ~bit; HN &= ~bit; }
				else if (now == adjusted + 1) { HP |= bit; HN &= ~bit; }
				adjusted = now;
			}
		}
		else if (score < compare)
		{
			forceMask |= 1;
			for (int k = 1; k < 64; k++)
			{
				const uint64_t bit = 1ULL << k;
				compare += (int32_t)((HP >> k) & 1) - (int32_t)((HN >> k) & 1);
				if (score < compare) { HP |= bit; HN &= ~bit; forceMask |= bit; }
				if (score == compare) { HP &= ~bit; HN &= ~bit; }
				score++;
				if (score >= compare) break;
			}
		}
	}
	else forceMask = Ones;
	if (ws.end < result.minScore) { result.minScore = ws.end; result.minOffset = 1; }
	own.start = ws;
	own.exists = 1;
	const uint64_t forceEq = prev.exists ? Ones : ~1ULL;
	uint64_t outP = 0, outN = 0;
	int pos = 1;
	for (; pos < in.length; pos++)
	{
		const uint64_t Eq = eqAt<Ambiguous>(in, ambiguous, pos) & forceEq;
		WS next = nextColumn(Eq, ws, (HP >> pos) & 1, (HN >> pos) & 1, Ph, Mh);
		const uint64_t f = (forceMask >> pos) & 1;
		next.VP &= ~f;
		next.VN |= f;
		if (hasExtra) next = merge<Wide>(next, in.extra);
		outP |= (uint64_t)(next.end == ws.end + 1) << pos;
		outN |= (uint64_t)(next.end == ws.end - 1) << pos;
		ws = next;
		if (ws.end < result.minScore) { result.minScore = ws.end; result.minOffset = pos; }
		const int32_t x = maxX<XMode>(ws, in.seqOffset, in.errorCost, Mh);
		if (x > result.maxX) result.maxX = x;
	}
	own.HP = outP;
	own.HN = outN;
	result.columns = pos;
	own.stop = ws;
	return result;
}
}
