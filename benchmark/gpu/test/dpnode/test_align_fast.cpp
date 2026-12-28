// GaAlignFast.h against the unmodified upstream WordSlice.h (private members opened for the test). Exit 1 on any difference.
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <limits>
#include <tuple>
#include <utility>
#include <algorithm>
#include <cmath>
#define private public
#include "WordSlice.h"
#undef private
#include "GaAlignFast.h"
using S = WordSlice<size_t, long long, uint64_t>;

int main()
{
	uint64_t x = 88172645463325252ULL, cases = 0, fallback = 0, maskBad = 0, xBad = 0;
	const auto random = [&] { x ^= x << 13; x ^= x >> 7; x ^= x << 17; return x; };
	const auto word = [&] { switch (random() % 6) { case 0: return random(); case 1: return random() & random() & random(); case 2: return random() | random() | random();
		case 3: return (uint64_t)0; case 4: return ~(uint64_t)0; default: return ~(uint64_t)0 << (random() % 64); } };
	for (int i = 0; i < 20000000; i++)
	{
		uint64_t lp = word(), ln = word() & ~lp, rp = word(), rn = word() & ~rp;
		const int d = (int)(random() % 281) - 140, small = (int)(random() % 9) - 4, diff = i % 2 ? d : small;
		uint64_t ls, rs;
		cases++;
		if (gaalign::masks(lp, ln, rp, rn, diff, ls, rs)) maskBad += S::differenceMasksBitTwiddle(lp, ln, rp, rn, diff) != std::make_pair(ls, rs);
		else fallback++;
		const uint64_t c = random() & random() | 1;
		const int cost = i % 4 ? 101 + random() % 300 : 400;
		long long best = std::numeric_limits<long long>::min();
		const S s(lp, ln, 500);
		for (int k = 0; k < 64; k++) if (c >> k & 1) best = std::max(best, 100LL * (k + 1) - cost * (s.getValue(k) - s.getScoreBeforeStart()));
		xBad += best != gadp::maxXWide(gadp::WS { lp, ln, 0 }, c, cost);
	}
	for (int up = 0; up < 2; up++) // extreme words at the cost limit used by the patch
	{
		const S s(up ? ~0ULL : 0, up ? 0 : ~0ULL, 0);
		for (int k = 0; k < 64; k++) xBad += gadp::maxXWide(gadp::WS { s.VP, s.VN, 0 }, 1ULL << k, 400) != 100 * (k + 1) - 400 * (up ? k + 1 : -(k + 1));
	}
	printf("cases %llu (fallback %llu) | mask differences %llu | x-score differences %llu\n", (unsigned long long)cases, (unsigned long long)fallback, (unsigned long long)maskBad, (unsigned long long)xBad);
	return maskBad + xBad != 0;
}
