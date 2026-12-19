#!/usr/bin/env python3
"""Edge-case GFA files for the G5 review. usage: gen_cases.py OUTDIR [--big]"""
import gzip
import os
import random
import subprocess
import sys
import zlib
from pathlib import Path

out = Path(sys.argv[1])
big = "--big" in sys.argv
out.mkdir(parents=True, exist_ok=True)
rng = random.Random(7)


_TABLE = bytes(b"ACGT"[i & 3] for i in range(256))


def seq(n, alphabet="ACGT"):
    if alphabet == "ACGT" and n > 10000:
        return rng.randbytes(n).translate(_TABLE).decode()
    return "".join(rng.choice(alphabet) for _ in range(n))


def w(name, data):
    if isinstance(data, str):
        data = data.encode("latin-1")
    (out / name).write_bytes(data)


def gz(data, level=6, mtime=0):
    if isinstance(data, str):
        data = data.encode("latin-1")
    return gzip.compress(data, compresslevel=level, mtime=mtime)


base = "H\tVN:Z:1.0\nS\ta\tACGTACGTAC\nS\tb\tGGGTTTAAACCC\nL\ta\t+\tb\t-\t3M\nL\tb\t+\ta\t+\t0M\nS\tc\tnnnACGTryk\nL\tc\t-\ta\t-\t2M\n"
w("basic.gfa", base)
w("crlf.gfa", base.replace("\n", "\r\n"))
w("spaces.gfa", "S  a   ACGTACGTAC  extra\nS\t\tb \t GGGTTTAAACCC\t\r\nL a + b - 3M\nL\tb\t+\ta\t+\t0M   \n")
w("vtff.gfa", "S\va\fACGTACGTAC\nS\tb\tGGGTTT\nL\ta\v+\fb\t-\t3M\n")
w("leading_ws.gfa", " S\tz\tACGT\n\tL\ta\t+\tb\t+\t0M\nS\ta\tACGT\nS\tb\tACGT\nL\ta\t+\tb\t+\t0M\n")
w("other_lines.gfa", "# comment\nH\tVN\nP\tp1\ta+,b-\t*\nW\tx\ns\tq\tACGT\nl\tq\nS\ta\tACGT\nC\tc\nS\tb\tAC\nL\ta\t+\tb\t+\t1M\n\n\n\r\n\r\n")
w("dup_s.gfa", "S\ta\tACGT\nS\tb\tCCCC\nS\ta\tTTTTTTTT\nL\ta\t+\tb\t+\t1M\nS\tb\tGG\n")
w("names_in_l_first.gfa", "L\tz\t+\ty\t-\t0M\nL\ty\t+\tx\t+\t2M\nS\tx\tACGTA\nS\ty\tAAAAA\nS\tz\tCCCCCCC\n")
w("no_trailing_nl_s.gfa", "S\ta\tACGT\nL\ta\t+\tb\t+\t0M\nS\tb\tACGTTT")
w("no_trailing_nl_l.gfa", "S\ta\tACGT\nS\tb\tACGTTT\nL\ta\t+\tb\t+\t1M")
w("no_trailing_nl_cr.gfa", "S\ta\tACGT\r\nS\tb\tACGTTT\r")
w("only_newlines.gfa", "\n\n\n")
w("empty.gfa", "")
w("nul_bytes.gfa", "S\ta\tACGT\n\x00S\tb\tAC\nS\tc\tA\x00C\n")
w("nul_in_name.gfa", "S\ta\x00b\tACGT\nS\tb\tAC\n")
w("highbytes.gfa", "S\t\xe7\xfc\xa0x\tACGT\nS\tb\tAC\nL\t\xe7\xfc\xa0x\t+\tb\t+\t1M\n")
w("iupac.gfa", "S\ta\t" + seq(1000, "ACGTNRYKMSWBDHVacgtnrykmswbdhv") + "\n")
w("long_nodes.gfa", "".join("S\tn%d\t%s\n" % (i, seq(rng.randint(1, 5000))) for i in range(300)))
w("seq_extra_fields.gfa", "S\ta\tACGT\tLN:i:4\tSN:Z:chr1\nS\tb\tAC\tRC:i:5\n")
# errors
w("err_invalid_char.gfa", "S\ta\tACGTX\nS\tb\tAC\n")
w("err_invalid_then_lstar.gfa", "S\ta\tACGTX\nS\tb\tACGT\nL\ta\t+\tb\t+\t*\n")
w("err_invalid_then_snostar.gfa", "S\ta\tAC!GT\nS\tb\t*\n")
w("err_invalid_then_assert.gfa", "S\ta\tACGTX\nL\ta\tx\tb\t+\t0M\nS\tb\tACGT\n")
w("err_invalid_then_stol.gfa", "S\ta\tACGTX\nS\tb\tACGT\nL\ta\t+\tb\t+\tM\n")
w("err_lstar_then_invalid.gfa", "S\tb\tACGT\nL\ta\t+\tb\t+\t*\nS\ta\tACGTX\n")
w("err_two_invalid.gfa", "S\ta\tACGTX\nS\tb\tACGTZ\n")
w("err_star_seq.gfa", "S\ta\t*\nS\tb\tAC\n")
w("err_star_prefix.gfa", "S\ta\t*A\nS\tb\tAC\n")
w("err_noseq.gfa", "S\ta\nS\tb\tAC\n")
w("err_noseq_ws.gfa", "S\ta \t \r\nS\tb\tAC\n")
w("err_missing_overlap.gfa", "S\ta\tACGT\nS\tb\tACGT\nL\ta\t+\tb\t+\n")
w("err_overlap_I.gfa", "S\ta\tACGT\nS\tb\tACGT\nL\ta\t+\tb\t+\t2I\n")
w("err_overlap_alpha.gfa", "S\ta\tACGT\nS\tb\tACGT\nL\ta\t+\tb\t+\tabc\n")
w("err_overlap_neg.gfa", "S\ta\tACGT\nS\tb\tACGT\nL\ta\t+\tb\t+\t-2M\n")
w("err_overlap_too_big.gfa", "S\ta\tACGT\nS\tb\tACGTAA\nL\ta\t+\tb\t+\t4M\n")
w("err_missing_node.gfa", "S\ta\tACGT\nL\ta\t+\tq\t+\t0M\n")
w("err_bad_orient.gfa", "S\ta\tACGT\nS\tb\tACGT\nL\ta\t*\tb\t+\t0M\n")
w("err_s_token.gfa", "Sx\ta\tACGT\n")
w("err_l_token.gfa", "S\ta\tACGT\nLL\ta\t+\ta\t+\t0M\n")
w("err_overlap_huge.gfa", "S\ta\tACGT\nS\tb\tACGT\nL\ta\t+\tb\t+\t99999999999999999999M\n")

# gzip family (names must end in .gfa.gz)
w("gz_basic.gfa.gz", gz(base))
w("gz_level1.gfa.gz", gz(base * 3, level=1))
w("gz_level0_stored.gfa.gz", gz(base, level=0))
parts = [l + "\n" for l in base.strip("\n").split("\n")]
w("gz_members_per_line.gfa.gz", b"".join(gz(p) for p in parts))
w("gz_members_split_midline.gfa.gz", gz(base[:17]) + gz(base[17:40]) + gz(b"") + gz(base[40:]))
w("gz_empty_member_first.gfa.gz", gz(b"") + gz(base))
w("gz_empty_only.gfa.gz", gz(b""))
w("gz_text_content.gfa.gz", base)
w("gz_zero_bytes.gfa.gz", b"")
w("gz_one_byte.gfa.gz", b"S")
zl = zlib.compress(base.encode())
w("gz_zlib_wrapped.gfa.gz", zl)
w("gz_trailing_zeros.gfa.gz", gz(base) + b"\x00" * 16)
w("gz_trailing_garbage.gfa.gz", gz(base) + b"garbage\n")
w("gz_then_zlib.gfa.gz", gz(base) + zlib.compress(b"S\tq\tACGT\n"))
full = gz(base * 50)
w("gz_truncated_mid.gfa.gz", full[: len(full) // 2])
w("gz_truncated_trailer.gfa.gz", full[:-4])
bad = bytearray(full)
bad[-6] ^= 0xFF  # CRC32 corrupted
w("gz_bad_crc.gfa.gz", bytes(bad))
# gzip with FNAME / FCOMMENT via system gzip -N
(out / "tmp_fname.gfa").write_text(base)
subprocess.run(["gzip", "-N", "-f", "-k", str(out / "tmp_fname.gfa")], check=True)
os.rename(out / "tmp_fname.gfa.gz", out / "gz_fname_header.gfa.gz")
os.remove(out / "tmp_fname.gfa")
# bgzip (BGZF: FEXTRA + many members + EOF block)
mid = "".join("S\tn%d\t%s\nL\tn%d\t+\tn%d\t+\t0M\n" % (i, seq(rng.randint(1, 3000)), i, (i + 1) % 2000) for i in range(2000))
(out / "bg.gfa").write_text(mid)
with open(out / "gz_bgzf.gfa.gz", "wb") as fh:
    subprocess.run(["bgzip", "-c", str(out / "bg.gfa")], check=True, stdout=fh)
os.rename(out / "bg.gfa", out / "bgzf_plain.gfa")
# missing file
if big:
    # > 64 MiB: many lines crossing chunk boundaries, a 100 MiB single-line node, a late error after an early error
    lines = []
    total = 0
    i = 0
    while total < 200 << 20:
        s = "S\tn%d\t%s\n" % (i, seq(rng.choice([1, 63, 64, 65, 1000, 20000, 300000])))
        lines.append(s)
        if i > 0:
            lines.append("L\tn%d\t%s\tn%d\t%s\t0M\n" % (i - 1, rng.choice("+-"), i, rng.choice("+-")))
        total += len(s)
        i += 1
    body = "".join(lines)
    w("big_many_lines.gfa", body)
    w("big_many_lines_crlf.gfa", body.replace("\n", "\r\n"))
    w("big_many_lines.gfa.gz", gz(body, level=1))
    longseq = seq(100 << 20)
    w("big_long_line.gfa", "S\ta\tACGT\nS\tlong\t" + longseq + "\nS\tb\tAC\nL\ta\t+\tlong\t+\t2M\n")
    w("big_long_line_nonl.gfa", "S\ta\tACGT\nS\tlong\t" + longseq)
    w("big_long_line.gfa.gz", gz("S\ta\tACGT\nS\tlong\t" + longseq + "\nS\tb\tAC\nL\ta\t+\tlong\t+\t2M\n", level=1))
    # early invalid char in chunk 1, L error ~150 MiB later (different chunk)
    w("big_err_invalid_then_late_l.gfa", "S\tbad\tACGTX\n" + body + "L\tn0\t+\tn1\t+\t*\n")
    # early L error, invalid sequence later in a different chunk
    w("big_err_l_then_late_invalid.gfa", "S\tq\tACGT\nL\tq\t+\tq\t+\t*\n" + body + "S\tbad\tACGTX\n")
print("cases in", out)
