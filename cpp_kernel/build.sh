#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
echo "Building librisk_kernel.so and aegis_bench with g++ -O3 -march=native..."
g++ -std=c++17 -O3 -march=native -pthread -shared -fPIC risk_kernel.cpp -o librisk_kernel.so
g++ -std=c++17 -O3 -march=native -pthread bench_main.cpp risk_kernel.cpp -o aegis_bench
./aegis_bench
