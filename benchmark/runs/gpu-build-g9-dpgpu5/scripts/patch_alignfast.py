"""G9 (D3): hook GaAlignFast.h into the staged WordSlice.h. Usage: patch_alignfast.py <staged GraphAligner tree>"""
import shutil
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
src = Path(sys.argv[1]) / "src"
for name in ("GaAlignFast.h", "GaDpNode.h"):
    shutil.copy(here / "src" / name, src / name)
path = src / "WordSlice.h"
raw = path.read_bytes()
crlf = b"\r\n" in raw
text = raw.decode().replace("\r\n", "\n")
MASKS = """		auto result = differenceMasksBitTwiddle(leftVP, leftVN, rightVP, rightVN, scoreDifference);
"""
LOOP = """		ScoreType zeroScore = seqOffset * 100 - scoreBeforeStart * errorCost;
"""
for old, new in (
    ("#define WordSlice_h\n", '#define WordSlice_h\n\n#include "GaAlignFast.h"\n'),
    (MASKS, """#ifdef __AVX2__
		if (gaalign::fast)
		{
			uint64_t ls, rs;
			if (gaalign::masks(leftVP, leftVN, rightVP, rightVN, scoreDifference, ls, rs))
			{
				if (__builtin_expect(gaalign::verify, 0))
				{
					gaalign::counts.masks++;
					if (differenceMasksBitTwiddle(leftVP, leftVN, rightVP, rightVN, scoreDifference) != std::pair<uint64_t, uint64_t>(ls, rs)) gaalign::mismatch("masks");
				}
				return std::make_pair(ls, rs);
			}
		}
#endif
""" + MASKS),
    (LOOP, LOOP + """#ifdef __AVX2__
		ScoreType fastResult = 0;
		if (gaalign::fast && errorCost > 0 && errorCost <= 400)
		{
			fastResult = zeroScore + gadp::maxXWide(gadp::WS { VP, VN, 0 }, possibleLocalMinima, (int32_t)errorCost);
			if (__builtin_expect(!gaalign::verify, 1)) return fastResult;
			gaalign::counts.xscores++;
		}
		else if (__builtin_expect(gaalign::fast, 0)) gaalign::unsupportedCost(errorCost);
#endif
"""),
    ("		result += zeroScore;\n		return result;\n", """		result += zeroScore;
#ifdef __AVX2__
		if (gaalign::verify && errorCost > 0 && errorCost <= 400 && result != fastResult) gaalign::mismatch("xscore");
#endif
		return result;
"""),
):
    if text.count(old) != 1:
        raise ValueError(f"Expected one source anchor in WordSlice.h: {old!r}")
    text = text.replace(old, new)
path.write_bytes(text.replace("\n", "\r\n").encode() if crlf else text.encode())

path = src / "GraphAlignerBitvectorBanded.h"
raw = path.read_bytes()
crlf = b"\r\n" in raw
text = raw.decode().replace("\r\n", "\n")
CALL = """				nodeCalc = BV::calculateNodeClipPrecise(params, i, thisNode, EqV, previousThisNode, *extras, previousBand, params.graph.NodeChunks(i), extraSlice, j);
"""
if text.count(CALL) != 1:
    raise ValueError("Expected one node calculation call in GraphAlignerBitvectorBanded.h")
text = text.replace(CALL, """#ifdef __AVX2__
				bool gaDone = false;
				if (gaalign::fastNode)
				{
					const auto& gaIn = params.graph.InNeighbors(i);
					auto gaOwn = thisNode;
					gaDone = gaalign::node(i, gaOwn, previousThisNode, *extras, EqV, params.graph.NodeChunks(i), extraSlice, j, params.XscoreErrorCost, params.graph.NodeLength(i), gaIn.size() == 1 && previousBand[gaIn[0]], nodeCalc);
					if (gaDone && __builtin_expect(gaalign::verify, 0))
					{
						auto want = thisNode;
						const NodeCalculationResult w = BV::calculateNodeClipPrecise(params, i, want, EqV, previousThisNode, *extras, previousBand, params.graph.NodeChunks(i), extraSlice, j);
						const auto same = [](const WordSlice& a, const WordSlice& b) { return a.VP == b.VP && a.VN == b.VN && a.scoreEnd == b.scoreEnd; };
						gaalign::counts.nodes++;
						if (!same(want.startSlice, gaOwn.startSlice) || !same(want.endSlice, gaOwn.endSlice) || want.HP[0] != gaOwn.HP[0] || want.HN[0] != gaOwn.HN[0] || want.exists != gaOwn.exists || want.minScore != gaOwn.minScore
							|| w.minScore != nodeCalc.minScore || w.minScoreNode != nodeCalc.minScoreNode || w.minScoreNodeOffset != nodeCalc.minScoreNodeOffset || w.maxExactEndposScore != nodeCalc.maxExactEndposScore
							|| w.maxExactEndposNode != nodeCalc.maxExactEndposNode || w.cellsProcessed != nodeCalc.cellsProcessed) gaalign::mismatch("node");
					}
					if (gaDone) thisNode = gaOwn;
				}
				if (!gaDone)
#endif
""" + CALL)
path.write_bytes(text.replace("\n", "\r\n").encode() if crlf else text.encode())
