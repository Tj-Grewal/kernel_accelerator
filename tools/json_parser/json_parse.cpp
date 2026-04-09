#include <chrono>
#include <cctype>
#include <cstring>
#include <fstream>
#include <iostream>
#include <sstream>
#include <string>

#ifdef USE_AVX2
#include <immintrin.h>
#endif

namespace {
struct JsonStats {
    long long objects = 0;
    long long arrays = 0;
    long long strings = 0;
    long long numbers = 0;
    long long bools = 0;
    long long nulls = 0;
    long long colons = 0;
    long long commas = 0;
    long long string_bytes = 0;
    long long escapes = 0;
};

struct StructuralCounts {
    long long lbrace = 0;
    long long rbrace = 0;
    long long lbracket = 0;
    long long rbracket = 0;
    long long quote = 0;
    long long colon = 0;
    long long comma = 0;
};

#ifdef USE_AVX2
StructuralCounts count_structural_avx2(const unsigned char* data, size_t len) {
    StructuralCounts counts;
    size_t i = 0;

    const __m256i c_lbrace = _mm256_set1_epi8('{');
    const __m256i c_rbrace = _mm256_set1_epi8('}');
    const __m256i c_lbracket = _mm256_set1_epi8('[');
    const __m256i c_rbracket = _mm256_set1_epi8(']');
    const __m256i c_quote = _mm256_set1_epi8('"');
    const __m256i c_colon = _mm256_set1_epi8(':');
    const __m256i c_comma = _mm256_set1_epi8(',');

    for (; i + 32 <= len; i += 32) {
        __m256i chunk = _mm256_loadu_si256(reinterpret_cast<const __m256i*>(data + i));

        int lbrace_mask = _mm256_movemask_epi8(_mm256_cmpeq_epi8(chunk, c_lbrace));
        int rbrace_mask = _mm256_movemask_epi8(_mm256_cmpeq_epi8(chunk, c_rbrace));
        int lbracket_mask = _mm256_movemask_epi8(_mm256_cmpeq_epi8(chunk, c_lbracket));
        int rbracket_mask = _mm256_movemask_epi8(_mm256_cmpeq_epi8(chunk, c_rbracket));
        int quote_mask = _mm256_movemask_epi8(_mm256_cmpeq_epi8(chunk, c_quote));
        int colon_mask = _mm256_movemask_epi8(_mm256_cmpeq_epi8(chunk, c_colon));
        int comma_mask = _mm256_movemask_epi8(_mm256_cmpeq_epi8(chunk, c_comma));

        counts.lbrace += __builtin_popcount(lbrace_mask);
        counts.rbrace += __builtin_popcount(rbrace_mask);
        counts.lbracket += __builtin_popcount(lbracket_mask);
        counts.rbracket += __builtin_popcount(rbracket_mask);
        counts.quote += __builtin_popcount(quote_mask);
        counts.colon += __builtin_popcount(colon_mask);
        counts.comma += __builtin_popcount(comma_mask);
    }

    for (; i < len; ++i) {
        switch (data[i]) {
            case '{':
                counts.lbrace++;
                break;
            case '}':
                counts.rbrace++;
                break;
            case '[':
                counts.lbracket++;
                break;
            case ']':
                counts.rbracket++;
                break;
            case '"':
                counts.quote++;
                break;
            case ':':
                counts.colon++;
                break;
            case ',':
                counts.comma++;
                break;
            default:
                break;
        }
    }

    return counts;
}
#else
StructuralCounts count_structural_avx2(const unsigned char* data, size_t len) {
    StructuralCounts counts;
    for (size_t i = 0; i < len; ++i) {
        switch (data[i]) {
            case '{':
                counts.lbrace++;
                break;
            case '}':
                counts.rbrace++;
                break;
            case '[':
                counts.lbracket++;
                break;
            case ']':
                counts.rbracket++;
                break;
            case '"':
                counts.quote++;
                break;
            case ':':
                counts.colon++;
                break;
            case ',':
                counts.comma++;
                break;
            default:
                break;
        }
    }
    return counts;
}
#endif

bool starts_with(const unsigned char* data, size_t len, size_t pos, const char* token) {
    size_t tlen = std::strlen(token);
    if (pos + tlen > len) {
        return false;
    }
    return std::memcmp(data + pos, token, tlen) == 0;
}

void parse_json(const unsigned char* data, size_t len, JsonStats& stats) {
    bool in_string = false;
    bool escape = false;

    for (size_t i = 0; i < len; ++i) {
        unsigned char c = data[i];

        if (in_string) {
            if (escape) {
                escape = false;
                stats.string_bytes++;
                continue;
            }
            if (c == '\\') {
                escape = true;
                stats.escapes++;
                continue;
            }
            if (c == '"') {
                in_string = false;
                stats.strings++;
                continue;
            }
            stats.string_bytes++;
            continue;
        }

        switch (c) {
            case '{':
                stats.objects++;
                continue;
            case '[':
                stats.arrays++;
                continue;
            case ':':
                stats.colons++;
                continue;
            case ',':
                stats.commas++;
                continue;
            case '"':
                in_string = true;
                continue;
            default:
                break;
        }

        if (std::isspace(c)) {
            continue;
        }

        if (starts_with(data, len, i, "true")) {
            stats.bools++;
            i += 3;
            continue;
        }
        if (starts_with(data, len, i, "false")) {
            stats.bools++;
            i += 4;
            continue;
        }
        if (starts_with(data, len, i, "null")) {
            stats.nulls++;
            i += 3;
            continue;
        }

        if (c == '-' || std::isdigit(c)) {
            size_t start = i;
            if (c == '-') {
                i++;
                if (i >= len || !std::isdigit(data[i])) {
                    i = start;
                    continue;
                }
            }
            while (i < len && std::isdigit(data[i])) {
                i++;
            }
            if (i < len && data[i] == '.') {
                i++;
                while (i < len && std::isdigit(data[i])) {
                    i++;
                }
            }
            if (i < len && (data[i] == 'e' || data[i] == 'E')) {
                i++;
                if (i < len && (data[i] == '+' || data[i] == '-')) {
                    i++;
                }
                while (i < len && std::isdigit(data[i])) {
                    i++;
                }
            }
            stats.numbers++;
            i--;
        }
    }
}
}  // namespace

int main(int argc, char* argv[]) {
    if (argc != 2) {
        std::cerr << "{\"error\": \"Usage: ./json_parse <file_path>\"}" << std::endl;
        return 1;
    }

    std::string file_path = argv[1];
    std::ifstream file(file_path, std::ios::binary);
    if (!file.is_open()) {
        std::cerr << "{\"error\": \"Could not open file: " << file_path << "\"}" << std::endl;
        return 1;
    }

    std::stringstream buffer;
    buffer << file.rdbuf();
    std::string payload = buffer.str();
    file.close();

    const unsigned char* data = reinterpret_cast<const unsigned char*>(payload.data());
    size_t len = payload.size();

    JsonStats stats;

    auto t_start = std::chrono::high_resolution_clock::now();
    StructuralCounts structural = count_structural_avx2(data, len);
    parse_json(data, len, stats);
    auto t_end = std::chrono::high_resolution_clock::now();
    auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(t_end - t_start).count();

    std::cout << "{"
              << "\"status\": \"success\", "
              << "\"result\": \"Objects " << stats.objects
              << ", Arrays " << stats.arrays
              << ", Strings " << stats.strings
              << ", Numbers " << stats.numbers
              << ", Bools " << stats.bools
              << ", Nulls " << stats.nulls
              << "\", "
              << "\"stats\": {"
              << "\"objects\": " << stats.objects << ", "
              << "\"arrays\": " << stats.arrays << ", "
              << "\"strings\": " << stats.strings << ", "
              << "\"numbers\": " << stats.numbers << ", "
              << "\"bools\": " << stats.bools << ", "
              << "\"nulls\": " << stats.nulls << ", "
              << "\"colons\": " << stats.colons << ", "
              << "\"commas\": " << stats.commas << ", "
              << "\"string_bytes\": " << stats.string_bytes << ", "
              << "\"escapes\": " << stats.escapes
              << "}, "
              << "\"structural_counts\": {"
              << "\"lbrace\": " << structural.lbrace << ", "
              << "\"rbrace\": " << structural.rbrace << ", "
              << "\"lbracket\": " << structural.lbracket << ", "
              << "\"rbracket\": " << structural.rbracket << ", "
              << "\"quote\": " << structural.quote << ", "
              << "\"colon\": " << structural.colon << ", "
              << "\"comma\": " << structural.comma
              << "}, "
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
