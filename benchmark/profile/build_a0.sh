#!/usr/bin/env bash
set -euo pipefail

profile_dir=$(cd -- "$(dirname -- "$0")" && pwd)
root=$(cd -- "$profile_dir/../.." && pwd)
upstream="$root/GraphAligner"
prefix="$root/.graphaligner-build-env"
build=$(mktemp -d "${TMPDIR:-/tmp}/moolut-a0-build.XXXXXXXX")
output=${1:?Specify a new or existing profile build output directory}
mkdir -p "$output"
output=$(realpath "$output")

cp -a "$upstream/src" "$build/src"
cp "$upstream/makefile" "$build/"
cp "$profile_dir/A0Profile.h" "$build/src/"
for component in .git BBHash MEMfinder concurrentqueue cxxopts parallel-hashmap zstr; do
    ln -s "$upstream/$component" "$build/$component"
done
mkdir "$build/obj"
for object in "$upstream"/obj/*.o; do
    case ${object##*/} in
        Aligner.o|GraphAlignerWrapper.o|MinimizerSeeder.o) continue ;;
    esac
    ln -s "$object" "$build/obj/${object##*/}"
done
python3 -B "$profile_dir/instrument_a0.py" "$build/src"
printf 'Profile staging directory %s\n' "$build"

export PATH="$prefix/bin:$PATH"
export PKG_CONFIG_PATH="$prefix/lib/pkgconfig"
export CPLUS_INCLUDE_PATH="$prefix/include:$prefix/include/bamtools"
export LIBRARY_PATH="$prefix/lib"
compiler="$prefix/bin/x86_64-conda-linux-gnu-c++"
git -C "$upstream" rev-parse HEAD
git -C "$upstream" status --short
git -C "$upstream" submodule status --recursive
"$compiler" --version

# AlignerMain already records the pinned upstream commit. Reuse it and the
# unaffected objects from the baseline build. This profile has its own hash.
make -C "$build" -j "${A0_BUILD_JOBS:-2}" -o obj/AlignerMain.o "CXX=$compiler"
install -m 0755 "$build/bin/GraphAligner" "$output/GraphAligner.a0"
sha256sum "$output/GraphAligner.a0"
ldd "$output/GraphAligner.a0"
