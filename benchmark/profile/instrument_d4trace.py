"""Record the queue operations of sampled slices (cluster-5 forward jobs) for gpu/test/dpqueue. Usage: instrument_d4trace.py <src>
Environment: GA_TRACE_FILE, GA_TRACE_EVERY=<n> (every n-th slice of each thread).
File: per slice u32 count, then count x {u32 kind_and_node, u32 component, i32 score}; bit 31 set = pop of that node, else insert."""
import shutil
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import instrument_d0 as d0
from instrument_a0 import after, before, instrument


def main(source):
    shutil.copy(Path(__file__).resolve().parent / "D0Profile.h", source / "D0Profile.h")
    d0.banded(source / "GraphAlignerBitvectorBanded.h")
    d0.queue(source / "ComponentPriorityQueue.h")
    d0.words(source / "WordSlice.h")
    d0.driver(source / "GraphAligner.h")
    d0.aligner(source / "Aligner.cpp")
    instrument(source / "D0Profile.h", [
        before("struct Counters {", r'''struct Op { uint32_t node, component; int32_t score; };
inline thread_local bool tracing = false;
inline thread_local std::vector<Op> trace;
inline uint32_t narrow(uint64_t v) { if (v >= 1u << 31) std::abort(); return (uint32_t)v; }
inline void traceEnd()
{
	if (!tracing) return;
	tracing = false;
	if (trace.empty()) return;
	static std::mutex m;
	std::lock_guard<std::mutex> lock(m);
	static std::ofstream out(std::getenv("GA_TRACE_FILE"), std::ios::binary);
	const uint32_t n = trace.size();
	out.write((const char*)&n, 4);
	out.write((const char*)trace.data(), n * sizeof(Op));
	out.flush();
	if (!out) std::abort();
}
'''),
        after("#include <string>\n", "#include <vector>\n"),
    ])
    instrument(source / "ComponentPriorityQueue.h", [
        after("\tvoid insert(size_t component, int64_t score, const T& item)\n\t{\n\t\tsize_t index = getId(item);\n",
              "\t\tif (D0::tracing) { if (score >= INT32_MAX || score <= INT32_MIN) std::abort(); D0::trace.push_back({ D0::narrow(index), D0::narrow(component), (int32_t)score }); }\n"),
        after("\tvoid pop()\n\t{\n\t\tassert(activeQueues.size() > 0);\n\t\tsize_t index = activeQueues.top().index;\n",
              "\t\tif (D0::tracing) D0::trace.push_back({ D0::narrow(index) | 1u << 31, D0::narrow(activeQueues.top().component), (int32_t)activeQueues.top().score });\n"),
    ])
    path = source / "GraphAlignerBitvectorBanded.h"
    text = path.read_bytes().decode().replace("\r\n", "\n")
    start = text.index("NodeCalculationResult calculateSlice(")
    body = text.index("{\n", start) + 2
    text = text[:body] + ("\t\tstatic const uint64_t traceEvery = std::getenv(\"GA_TRACE_FILE\") ? std::strtoull(std::getenv(\"GA_TRACE_EVERY\"), nullptr, 10) : 0;\n"
        "\t\tstatic thread_local uint64_t traceCount = 0;\n"
        "\t\tif (traceEvery && D0::cluster == 4 && D0::direction == 0 && ++traceCount % traceEvery == 0) { D0::trace.clear(); D0::tracing = true; }\n") + text[body:]
    end = "\t\tcalculableQueue.clear();\n\n\t\treturn result;\n"
    if text.count(end) != 1:
        raise ValueError("slice end anchor")
    text = text.replace(end, "\t\tD0::traceEnd();\n" + end)
    path.write_bytes(text.encode())


if __name__ == "__main__":
    main(Path(sys.argv[1]))
