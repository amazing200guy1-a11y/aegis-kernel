@echo off
cd /d "%~dp0"
echo Building risk_kernel.dll and aegis_bench.exe via ziglang C++17 (-O3)...
python -m ziglang c++ -std=c++17 -O3 -shared risk_kernel.cpp -o risk_kernel.dll
python -m ziglang c++ -std=c++17 -O3 -DAEGIS_STATIC bench_main.cpp risk_kernel.cpp -o aegis_bench.exe
echo Build complete! Running 10,000,000-path benchmark...
aegis_bench.exe
