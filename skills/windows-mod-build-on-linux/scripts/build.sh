#!/usr/bin/env bash
# Build a Windows plugin DLL on Linux with MSVC under Wine. Configures once, then incremental.
# usage: MODBUILD_TOOLCHAIN=<dir> build.sh <source-dir> <build-dir> [extra cmake args]
# <dir> holds msvc/bin/x64 (msvc-wine), vcpkg/ and optionally triplets/.
set -euo pipefail
[ $# -ge 2 ] || { sed -n 2,4p "$0"; exit 2; }
T=${MODBUILD_TOOLCHAIN:?set MODBUILD_TOOLCHAIN to the toolchain folder}
SRC=$(realpath "$1"); BLD=$(realpath -m "$2"); shift 2
TRIPLET=${MODBUILD_TRIPLET:-x64-windows-static-md}
JOBS=${MODBUILD_JOBS:-$(( ($(nproc) + 1) / 2 ))}
FLAGS=${MODBUILD_CXXFLAGS:-/permissive- /Zc:preprocessor /EHsc /W4 -DWIN32_LEAN_AND_MEAN -DNOMINMAX -DUNICODE -D_UNICODE}
[ -x "$T/msvc/bin/x64/cl.exe" ] || { echo "BUILD: no cl.exe in $T/msvc/bin/x64" >&2; exit 2; }
[ -f "$SRC/CMakeLists.txt" ] || { echo "BUILD: no CMakeLists.txt in $SRC" >&2; exit 2; }
export VCPKG_ROOT=$T/vcpkg VCPKG_DEFAULT_BINARY_CACHE=${VCPKG_DEFAULT_BINARY_CACHE:-$T/vcpkg-bincache}
[ -d "$T/triplets" ] && export VCPKG_OVERLAY_TRIPLETS=$T/triplets
export PATH=$T/msvc/bin/x64:$PATH WINEDEBUG=-all
mkdir -p "$VCPKG_DEFAULT_BINARY_CACHE"
if [ ! -f "$BLD/build.ninja" ]; then
  nice -n 10 cmake -S "$SRC" -B "$BLD" -G Ninja -DCMAKE_SYSTEM_NAME=Windows \
    -DCMAKE_C_COMPILER=cl.exe -DCMAKE_CXX_COMPILER=cl.exe -DCMAKE_BUILD_TYPE=Release "-DCMAKE_CXX_FLAGS=$FLAGS" \
    "-DCMAKE_TOOLCHAIN_FILE=$VCPKG_ROOT/scripts/buildsystems/vcpkg.cmake" "-DVCPKG_TARGET_TRIPLET=$TRIPLET" \
    -DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreadedDLL "$@"
elif [ $# -gt 0 ]; then
  echo "BUILD: $BLD is already configured; extra cmake args need a fresh build folder" >&2; exit 2
fi
LOG=$(mktemp); trap 'rm -f "$LOG"' EXIT
set +e
nice -n 10 cmake --build "$BLD" -j "$JOBS" 2>&1 | tee "$LOG"; rc=${PIPESTATUS[0]}
if [ "$rc" -ne 0 ] && grep -q 'error C1001' "$LOG"; then
  echo "BUILD: internal compiler error C1001, retrying once" >&2
  nice -n 10 cmake --build "$BLD" -j "$JOBS"; rc=$?
fi
if [ "$rc" -eq 0 ]; then
  echo "BUILD: commit $(git -C "$SRC" rev-parse HEAD 2>/dev/null || echo unknown), $(git -C "$SRC" status --porcelain 2>/dev/null | wc -l) uncommitted files"
  find "$BLD" -maxdepth 2 -name '*.dll' -not -path '*/vcpkg_installed/*' -exec sha256sum {} +
fi
echo "BUILD: exit $rc"; exit "$rc"
