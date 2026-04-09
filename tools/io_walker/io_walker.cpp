#include <iostream>
#include <string>
#include <filesystem>
#include <chrono>

namespace fs = std::filesystem;

int main(int argc, char* argv[]) {
    // Agent provides the target directory path via command line
    if (argc != 2) {
        std::cerr << "{\"error\": \"Usage: ./io_walker_baseline <directory_path>\"}" << std::endl;
        return 1;
    }

    std::string dir_path = argv[1];
    
    if (!fs::exists(dir_path) || !fs::is_directory(dir_path)) {
        std::cerr << "{\"error\": \"Invalid directory path: " << dir_path << "\"}" << std::endl;
        return 1;
    }

    long long total_files = 0;
    long long total_size_bytes = 0;

    long long values[4] = {0, 0, 0, 0};
    auto t_start = std::chrono::high_resolution_clock::now();

    // --- I/O BOUND WORKLOAD ---
    // Recursively walk the directory tree, querying the OS for metadata on every single file.
    try {
        for (const auto& entry : fs::recursive_directory_iterator(dir_path, fs::directory_options::skip_permission_denied)) {
            if (fs::is_regular_file(entry)) {
                total_files++;
                total_size_bytes += fs::file_size(entry);
            }
        }
    } catch (const fs::filesystem_error& e) {
        std::cerr << "{\"error\": \"Filesystem error: " << e.what() << "\"}" << std::endl;
        return 1;
    }

    auto t_end = std::chrono::high_resolution_clock::now();
    auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(t_end - t_start).count();
    values[0] = ns;
    values[1] = 0;
    values[2] = 0;
    values[3] = 0;
    
    // Output a clean JSON string to stdout
    std::cout << "{"
              << "\"status\": \"success\", "
              << "\"result\": \"Found " << total_files << " files (" << total_size_bytes << " bytes)\", "
              << "\"metrics\": {"
              << "\"wall_ns\": " << values[0] << ", "
              << "\"cycles\": 0, "
              << "\"instructions\": " << values[1] << ", "
              << "\"branch_misses\": " << values[2] << ", "
              << "\"l3_misses\": " << values[3]
              << "}, "
              << "\"metrics_source\": \"wall_clock\""
              << "}" << std::endl;

    return 0;
}