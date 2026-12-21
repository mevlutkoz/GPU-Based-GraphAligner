// Upstream MinimizerSeeder.cpp line 444: startPos.width(log2(kmers.size())+1) with kmers.size() known only at run time.
#include <sdsl/int_vector.hpp>
#include <cmath>
#include <cstdio>
#include <cstdlib>
int main(int argc, char** argv)
{
	const size_t n = std::strtoull(argc > 1 ? argv[1] : "0", nullptr, 10);
	sdsl::int_vector<0> startPos;
	startPos.width(log2(n)+1);
	std::printf("n=%zu log2(n)+1=%g width=%u\n", n, double(log2(n)+1), (unsigned)startPos.width());
	return 0;
}
