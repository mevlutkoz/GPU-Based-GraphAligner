// Independent reviewer harness (G5): loads a GFA with upstream GfaGraph::LoadFromFile and with
// GaGfaLoad::load (fast mode), catching exceptions, and compares graph content or exception type + message.
// Assertions throw ThreadReadAssertion::AssertionFailure as in the real GraphAligner binary.
#include <cstdio>
#include <cstring>
#include <iostream>
#include <stdexcept>
#include <string>
#include <typeinfo>
#include <cxxabi.h>
#include "GfaGraph.h"
#include GFALOAD_HEADER
#include "ThreadReadAssertion.h"
#include "CommonUtils.h"
namespace CommonUtils {
InvalidGraphException::InvalidGraphException(const char* c) : std::runtime_error(c) {}
InvalidGraphException::InvalidGraphException(std::string c) : std::runtime_error(c) {} }
void ThreadReadAssertion::assertFailed(const char* expr, const char* file, int line)
{
	fprintf(stderr, "ASSERT %s %s:%d\n", expr, file, line);
	throw ThreadReadAssertion::AssertionFailure {};
}

struct Outcome
{
	bool ok = false;
	GfaGraph graph;
	std::string error;   // "<type>: <what>"
};

static std::string typeName(const char* mangled)
{
	int status = 0;
	char* d = abi::__cxa_demangle(mangled, nullptr, nullptr, &status);
	std::string r = status == 0 ? d : mangled;
	free(d);
	return r;
}

template <typename F>
static Outcome run(F f)
{
	Outcome o;
	try { o.graph = f(); o.ok = true; }
	catch (const ThreadReadAssertion::AssertionFailure&) { o.error = "AssertionFailure"; }
	catch (const std::exception& e) { o.error = typeName(typeid(e).name()) + ": " + e.what(); }
	catch (...) { o.error = "unknown exception"; }
	return o;
}

static bool sameDna(const DNAString& a, const DNAString& b)
{
	return a.size() == b.size() && a.GaRawStorage() == b.GaRawStorage() && (a.size() == 0 || a.GaRawLastCharOffset() == b.GaRawLastCharOffset());
}

static uint64_t mix(uint64_t h, const std::string& s) { for (unsigned char c : s) { h ^= c; h *= 1099511628211ULL; } h ^= 0xff; h *= 1099511628211ULL; return h; }
static std::string digest(const GfaGraph& g)
{
	uint64_t h = 1469598103934665603ULL; size_t bp = 0;
	for (auto& n : g.originalNodeName) h = mix(h, n);
	for (auto& e : g.edges) h = mix(h, std::to_string(std::get<0>(e).id) + (std::get<0>(e).end ? "+" : "-") + std::to_string(std::get<1>(e).id) + (std::get<1>(e).end ? "+" : "-") + std::to_string(std::get<2>(e)));
	for (auto& n : g.nodes) { h = mix(h, n.toString()); for (auto w : n.GaRawStorage()) h = mix(h, std::to_string(w)); h = mix(h, std::to_string(n.size() ? n.GaRawLastCharOffset() : 0)); bp += n.size(); }
	char buf[200]; snprintf(buf, sizeof buf, "nodes=%zu edges=%zu bp=%zu digest=%016llx", g.nodes.size(), g.edges.size(), bp, (unsigned long long)h);
	return buf;
}

int main(int argc, char** argv)
{
	setenv("GA_GFALOAD_MODE", "fast", 1);
	unsetenv("GA_GFALOAD_VERIFY");
	if (std::string(argv[1]) == "one")
	{
		// one <upstream|fast> <file>: separate process per loader (glibc assert aborts in upstream GfaGraph.o)
		std::string which = argv[2], file = argv[3];
		Outcome o = which == "upstream" ? run([&]() { return GfaGraph::LoadFromFile(file); }) : run([&]() { return GaGfaLoad::load(file); });
		printf("ONE %s\n", o.ok ? ("graph " + digest(o.graph)).c_str() : ("error " + o.error).c_str());
		return 0;
	}
	std::string file = argv[1];
	Outcome ref = run([&]() { return GfaGraph::LoadFromFile(file); });
	Outcome fast = run([&]() { return GaGfaLoad::load(file); });
	std::string verdict, detail;
	if (ref.ok != fast.ok) { verdict = "DIFF"; detail = std::string("upstream=") + (ref.ok ? "graph" : ref.error) + " | fast=" + (fast.ok ? "graph" : fast.error); }
	else if (!ref.ok) { verdict = ref.error == fast.error ? "SAME_ERROR" : "DIFF_ERROR"; detail = "upstream=" + ref.error + " | fast=" + fast.error; }
	else
	{
		const GfaGraph& a = ref.graph; const GfaGraph& b = fast.graph;
		std::string fail;
		if (a.nodes.size() != b.nodes.size()) fail = "nodes.size";
		else if (a.originalNodeName != b.originalNodeName) fail = "names";
		else if (a.edges != b.edges) fail = "edges";
		else for (size_t i = 0; i < a.nodes.size(); i++) if (!sameDna(a.nodes[i], b.nodes[i]) || a.nodes[i].toString() != b.nodes[i].toString()) { fail = "node " + std::to_string(i); break; }
		verdict = fail.empty() ? "SAME_GRAPH" : "DIFF_GRAPH";
		size_t bp = 0; for (auto& n : a.nodes) bp += n.size();
		detail = "nodes=" + std::to_string(a.nodes.size()) + " edges=" + std::to_string(a.edges.size()) + " bp=" + std::to_string(bp) + (fail.empty() ? "" : " first=" + fail)
			+ (fail == "nodes.size" ? " fast_nodes=" + std::to_string(b.nodes.size()) : "");
	}
	printf("CMP %s file=%s %s\n", verdict.c_str(), file.c_str(), detail.c_str());
	return verdict == "SAME_GRAPH" || verdict == "SAME_ERROR" ? 0 : 1;
}
