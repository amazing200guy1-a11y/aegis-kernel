cmake_minimum_required(VERSION 3.16)
project(aegis_risk_kernel LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

if(NOT MSVC)
  add_compile_options(-O3 -Wall -Wextra)
else()
  add_compile_options(/O2)
endif()

add_library(risk_kernel SHARED risk_kernel.cpp)
find_package(Threads REQUIRED)
target_link_libraries(risk_kernel PRIVATE Threads::Threads)

add_executable(aegis_bench bench_main.cpp risk_kernel.cpp)
target_compile_definitions(aegis_bench PRIVATE AEGIS_STATIC)
target_link_libraries(aegis_bench PRIVATE Threads::Threads)
