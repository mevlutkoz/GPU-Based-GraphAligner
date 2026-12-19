#!/usr/bin/env python3
"""Creates mutant copies of GaGfaLoad.h / GaIndexExtra.h (each replacement must apply exactly once)."""
from pathlib import Path
src = Path("/home/ubuntu/Masaüstü/moolut/benchmark/runs/gpu-build-g6b/source")
here = Path(__file__).resolve().parent
M = {
 "GaGfaLoad.h": {
  "g1_no_cr_space": [("c == '\\v' || c == '\\f' || c == '\\r'; }", "c == '\\v' || c == '\\f'; }")],
  "g2_drop_last_line_no_nl": [("const char* lineEnd = nl ? nl : end;", "if (!nl) break;\n\t\t\t\t\tconst char* lineEnd = nl;")],
  "g3_dup_first_wins": [("for (auto& task : chunkTasks.tasks) { result.nodes[task.id] = std::move(task.dna); taskCount++; }",
                         "for (auto& task : chunkTasks.tasks) { if (result.nodes[task.id].size() == 0) result.nodes[task.id] = std::move(task.dna); taskCount++; }")],
  "g4_ws_space_tab_only": [("static bool isSpace(char c) { return c == ' ' || c == '\\t' || c == '\\n' || c == '\\v' || c == '\\f' || c == '\\r'; }",
                            "static bool isSpace(char c) { return c == ' ' || c == '\\t' || c == '\\n' || c == '\\r'; }")],
  "g5_stop_after_first_member": [("if (state->block_state == ISAL_BLOCK_FINISH) { memberDone = true; continue; }",
                                  "if (state->block_state == ISAL_BLOCK_FINISH) { finished = true; break; }")],
  "g6_no_error_order": [("if (earlier) std::rethrow_exception(earlier);\n\t\t\tthrow;", "(void)earlier;\n\t\t\tthrow;")],
  "g8_remove_chunk_fix": [("for (auto& task : chunkTasks.tasks) encode(task);\n\t\t\t\t\tthrow;", "throw;")],
  "g7_lose_carry": [("memcpy(chunk->data.get(), carry.data(), carry.size());\n\t\t\t\t\tsize_t size = carry.size();",
                     "size_t size = 0;")],
 },
 "_skip": {
  "i1_quantile_plus1": [("size_t index = total * keepLeastFrequentFraction;", "size_t index = total * keepLeastFrequentFraction + 1;\n\t\tif (index > total) index = total;")],
  "i2_large_k_minus1": [("const size_t k = index - seen;", "const size_t k = index - seen == 0 ? 0 : index - seen - 1;")],
  "i3_no_clamp_large_guard": [("if (index == total) index = total - 1;", "")],
  "i4_first_wins": [("while (offset > current && !value[bigraph].compare_exchange_weak(current, offset, std::memory_order_relaxed)) {}",
                     "if (current == 0) value[bigraph].store(offset, std::memory_order_relaxed);")],
  "i5_no_skipstart": [("if (!skipStart) continue;", "")],
  "i6_plain_store_no_max": [("while (offset > current && !value[bigraph].compare_exchange_weak(current, offset, std::memory_order_relaxed)) {}",
                             "(void)current; value[bigraph].store(offset, std::memory_order_relaxed);")],
  "i7_histogram_mid_bucket_off": [("while (g >= offset[b + 1]) b++;", "while (g > offset[b + 1]) b++;")],
 },
}
for header, muts in M.items():
    if header == "_skip": continue
    text = (src / header).read_text()
    for name, reps in muts.items():
        t = text
        for old, new in reps:
            assert t.count(old) == 1, (name, old)
            t = t.replace(old, new)
        d = here / name
        d.mkdir(exist_ok=True)
        (d / header).write_text(t)
        print(name)
