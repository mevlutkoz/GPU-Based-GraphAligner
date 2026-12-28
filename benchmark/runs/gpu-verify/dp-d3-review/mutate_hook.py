"""GA_STAGE_HOOK: asamalanmis kopyada calisma zamaninda secilen hatalar (GA_MUT). Yalniz inceleme ikilisi."""
import sys
from pathlib import Path
p = Path(sys.argv[1]) / "GaDpNode.h"
t = p.read_text()
def r(a, b):
    global t
    assert t.count(a) == 1, a
    t = t.replace(a, b)
r("namespace gadp {\n", "#include <cstdlib>\nnamespace gadp {\ninline const int mut = std::getenv(\"GA_MUT\") ? std::atoi(std::getenv(\"GA_MUT\")) : 0;\n")
r("if (difference > down)", "if (difference > down - (mut == 1))")
r("_mm_set1_epi8((char)half)", "_mm_set1_epi8((char)(mut == 2 ? base : half))")
r("mid, row + 16)", "mid, row + (mut == 3 ? 15 : 16))")
r("difference + up > 127 || difference - down < -128", "difference + up > (mut == 4 ? 200 : 127) || difference - down < (mut == 4 ? -200 : -128)")
p.write_text(t)
