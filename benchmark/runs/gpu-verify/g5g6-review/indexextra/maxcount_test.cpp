// Independent reviewer unit test (G6b): GaIndexExtra::maxCount vs upstream initMaxCount (verbatim logic).
// Header under test is chosen with -DINDEXEXTRA_HEADER (original or a mutant copy).
#include <cstdio>
#include <random>
#include <string>
#include <vector>
#include <algorithm>
#include INDEXEXTRA_HEADER

// upstream MinimizerSeeder::initMaxCount, with buckets[b].locator->nbKeys() -> keys[b], getStart diff -> cnt[b][i]
static size_t upstreamMaxCount(const std::vector<size_t>& keys, const std::vector<std::vector<size_t>>& cnt, double keepLeastFrequentFraction)
{
	size_t maxCount = 0;
	std::vector<size_t> counts;
	for (size_t bucket = 0; bucket < keys.size(); bucket++)
	{
		if (keys[bucket] == 0) continue;
		for (size_t i = 0; i < keys[bucket]-1; i++)
		{
			counts.push_back(cnt[bucket][i]);
		}
	}
	std::sort(counts.begin(), counts.end());
	if (counts.size() == 0) return maxCount;
	size_t index = counts.size() * keepLeastFrequentFraction;
	if (index == counts.size()) index = counts.size()-1;
	maxCount = counts[index];
	maxCount += 1;
	return maxCount;
}

struct Case { std::string name; std::vector<size_t> keys; std::vector<std::vector<size_t>> cnt; };

int main()
{
	std::mt19937_64 rng(12345);
	std::vector<Case> cases;
	auto make = [&](const std::string& name, size_t buckets, auto keyGen, auto valGen)
	{
		Case c; c.name = name;
		for (size_t b = 0; b < buckets; b++)
		{
			size_t k = keyGen(b);
			c.keys.push_back(k);
			std::vector<size_t> v(k == 0 ? 0 : k - 1);
			for (auto& x : v) x = valGen();
			c.cnt.push_back(v);
		}
		cases.push_back(c);
	};
	make("no_buckets", 0, [](size_t) { return 0; }, [] { return 1; });
	make("all_keys_0_or_1", 20, [](size_t b) { return b % 2; }, [] { return 1; });
	make("single_count", 3, [](size_t b) { return b == 1 ? 2 : 0; }, [] { return 7; });
	make("single_large", 3, [](size_t b) { return b == 1 ? 2 : 1; }, [] { return 1000000; });
	make("all_large", 7, [](size_t) { return 5000; }, [&] { return 65536 + rng() % 1000; });
	make("all_large_ties", 7, [](size_t) { return 3000; }, [&] { return 65536 + rng() % 3; });
	make("boundary_65535_65536", 5, [](size_t) { return 4001; }, [&] { return rng() % 2 ? 65535 : 65536; });
	make("mostly_small_some_large", 20, [&](size_t) { return 1 + rng() % 200000; }, [&] { return rng() % 100 < 2 ? 65536 + rng() % 5000000 : 1 + rng() % 30; });
	make("half_large", 20, [&](size_t) { return 1 + rng() % 100000; }, [&] { return rng() % 2 ? 65536 + rng() % 10 : rng() % 65536; });
	make("empty_buckets_mixed", 50, [&](size_t b) { return b % 3 == 0 ? 0 : (b % 3 == 1 ? 1 : 1 + rng() % 70000); }, [&] { return 1 + rng() % 70000; });
	make("zeros_allowed", 5, [](size_t) { return 1000; }, [&] { return rng() % 3; });
	make("big_5M_heavy_tail", 20, [&](size_t) { return 250000 + rng() % 10; }, [&] { size_t r = rng() % 1000000; return r < 999000 ? 1 + r % 4 : 60000 + rng() % 20000; });
	const std::vector<double> fractions = { 0.0, 1e-9, 0.5, 0.9, 0.98, 0.998, 0.9998, 0.99999, 0.999999, 1.0 - 1e-12, 1.0 };
	size_t fail = 0, total = 0, largeBranch = 0;
	for (const auto& c : cases)
	{
		size_t nCounts = 0, nLarge = 0;
		for (auto& v : c.cnt) { nCounts += v.size(); for (auto x : v) nLarge += x >= 65536; }
		for (double f : fractions)
		{
			const size_t ref = upstreamMaxCount(c.keys, c.cnt, f);
			const size_t got = GaIndexExtra::maxCount(c.keys.size(), [&](size_t b) { return c.keys[b]; }, [&](size_t b, size_t i) { return c.cnt[b][i]; }, f);
			total++;
			if (ref >= 65537) largeBranch++;
			if (ref != got) { fail++; printf("MAXCOUNT FAIL case=%s fraction=%.12g counts=%zu large=%zu upstream=%zu fast=%zu\n", c.name.c_str(), f, nCounts, nLarge, ref, got); }
		}
		printf("case=%s counts=%zu large=%zu done\n", c.name.c_str(), nCounts, nLarge);
	}
	printf("MAXCOUNTTEST result=%s cases=%zu fail=%zu large_branch_results=%zu\n", fail ? "FAIL" : "OK", total, fail, largeBranch);
	return fail ? 1 : 0;
}
