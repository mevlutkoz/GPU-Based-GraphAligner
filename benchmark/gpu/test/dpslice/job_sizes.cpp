// Size of the dumped cluster-5 jobs: slices, seeds, nodes. Input for the rule that decides what goes to the GPU. Usage: job_sizes <job.bin>...
#include "DpJobs.h"
#include <algorithm>
int main(int argc, char** argv)
{
	printf("slices seeds nodes\n");
	for (int a = 1; a < argc; a++) { const JobData j(argv[a]); size_t seeds = 0, nodes = 0; for (const auto& s : j.slices) { seeds += s.seeds.size(); nodes += s.h.nodes; } printf("%zu %zu %zu\n", j.slices.size(), seeds, nodes); }
}
