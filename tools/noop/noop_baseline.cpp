/**
 * noop_baseline.cpp — No-op binary for PMU baseline subtraction.
 *
 * This binary does nothing except parse argv, emit a JSON result,
 * and exit.  When profiled under AMDuProf, it captures the PMU
 * overhead of process creation, CRT startup, dynamic linker, and
 * the uProf wrapper itself.  Subtract these counts from real tool
 * PMU measurements to isolate kernel-only counters.
 *
 * Build: g++ -std=c++17 -O3 noop_baseline.cpp -o noop_baseline.exe
 */

#include <chrono>
#include <iostream>

int main(int argc, char* argv[]) {
    // Accept (and ignore) the workload path argument so the invocation
    // signature matches real tool binaries.
    (void)argc;
    (void)argv;

    auto t_start = std::chrono::high_resolution_clock::now();
    // Intentionally empty — we are measuring process overhead only.
    auto t_end = std::chrono::high_resolution_clock::now();
    auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(
        t_end - t_start).count();

    std::cout << "{"
              << "\"status\": \"success\", "
              << "\"result\": \"noop baseline (0 work performed)\", "
              << "\"metrics\": {"
              << "\"wall_ns\": " << ns << ", "
              << "\"cycles\": 0, "
              << "\"instructions\": 0, "
              << "\"branch_misses\": 0, "
              << "\"l3_misses\": 0"
              << "}, "
              << "\"metrics_source\": \"wall_clock\""
              << "}" << std::endl;

    return 0;
}
