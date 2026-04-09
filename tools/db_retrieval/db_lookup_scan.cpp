#include <chrono>
#include <cstring>
#include <iostream>
#include <string>

#include <sqlite3.h>

namespace {
const char kNeedle[] = "CRITICAL ERROR";
constexpr int kNeedleLen = 14;
#ifdef USE_PREFETCH
#ifndef PREFETCH_DISTANCE
#define PREFETCH_DISTANCE 64
#endif
#ifndef PREFETCH_STRIDE
#define PREFETCH_STRIDE 64
#endif
#endif

bool contains_critical(const unsigned char* text, int len) {
    if (!text || len < kNeedleLen) {
        return false;
    }

    const unsigned char* end = text + len - kNeedleLen;
    const unsigned char* p = text;
    while (p <= end) {
#ifdef USE_PREFETCH
        // Prefetch sparingly to avoid turning prefetch itself into overhead.
        if ((((p - text) & (PREFETCH_STRIDE - 1)) == 0) && (p + PREFETCH_DISTANCE < end)) {
            __builtin_prefetch(p + PREFETCH_DISTANCE, 0, 1);
        }
#endif

        const void* next_c = std::memchr(p, 'C', static_cast<size_t>(end - p + 1));
        if (!next_c) {
            break;
        }

        p = static_cast<const unsigned char*>(next_c);
        if (std::memcmp(p, kNeedle, kNeedleLen) == 0) {
            return true;
        }
        ++p;
    }

    return false;
}
}  // namespace

int main(int argc, char* argv[]) {
    if (argc != 2) {
        std::cerr << "{\"error\": \"Usage: ./db_lookup_scan <db_file_path>\"}" << std::endl;
        return 1;
    }

    std::string db_path = argv[1];
    sqlite3* db = nullptr;

    if (sqlite3_open(db_path.c_str(), &db) != SQLITE_OK) {
        std::cerr << "{\"error\": \"Can't open database: " << sqlite3_errmsg(db) << "\"}" << std::endl;
        return 1;
    }

    const char* sql_query = "SELECT log_message FROM server_logs;";
    sqlite3_stmt* stmt = nullptr;

    if (sqlite3_prepare_v2(db, sql_query, -1, &stmt, nullptr) != SQLITE_OK) {
        std::cerr << "{\"error\": \"Failed to prepare statement: " << sqlite3_errmsg(db) << "\"}" << std::endl;
        sqlite3_close(db);
        return 1;
    }

    long long match_count = 0;
    long long total_bytes_scanned = 0;

    auto t_start = std::chrono::high_resolution_clock::now();

    int step_result = SQLITE_ROW;
    while ((step_result = sqlite3_step(stmt)) == SQLITE_ROW) {
        const unsigned char* text = sqlite3_column_text(stmt, 0);
        int len = sqlite3_column_bytes(stmt, 0);
        total_bytes_scanned += len;
        if (contains_critical(text, len)) {
            match_count++;
        }
    }

    auto t_end = std::chrono::high_resolution_clock::now();
    auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(t_end - t_start).count();

    sqlite3_finalize(stmt);
    sqlite3_close(db);

    if (step_result != SQLITE_DONE) {
        std::cerr << "{\"error\": \"Database execution failed during scan.\"}" << std::endl;
        return 1;
    }

    std::cout << "{"
              << "\"status\": \"success\", "
              << "\"result\": \"Found " << match_count
              << " critical errors. Scanned " << total_bytes_scanned
              << " bytes of match data.\", "
              << "\"metrics\": {"
              << "\"wall_ns\": " << ns << ", "
              << "\"cycles\": 0, "
              << "\"instructions\": 0, "
              << "\"branch_misses\": 0, "
              << "\"l3_misses\": 0"
              << "}, "
              << "\"metrics_source\": \"wall_clock\""
              << "}"
              << std::endl;

    return 0;
}
