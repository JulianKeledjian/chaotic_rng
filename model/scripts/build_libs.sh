#!/usr/bin/env bash
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
prefix="$root/.deps"
jobs=${JOBS:-4}
cmake -S "$root/third_party/systemc-3.0.2" -B "$root/build-deps/systemc" -DCMAKE_POLICY_VERSION_MINIMUM=3.5 -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_STANDARD=17 -DCMAKE_INSTALL_PREFIX="$prefix" -DBUILD_SHARED_LIBS=ON
cmake --build "$root/build-deps/systemc" -j "$jobs"
cmake --install "$root/build-deps/systemc"
SYSTEMC_HOME="$prefix" cmake -S "$root/third_party/systemc-ams-2.3.4" -B "$root/build-deps/ams" -DCMAKE_POLICY_VERSION_MINIMUM=3.5 -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_STANDARD=17 -DCMAKE_INSTALL_PREFIX="$prefix" -DCMAKE_CXX_FLAGS="-include $root/patches/systemc3_compat.h"
cmake --build "$root/build-deps/ams" -j "$jobs"
cmake --install "$root/build-deps/ams"
