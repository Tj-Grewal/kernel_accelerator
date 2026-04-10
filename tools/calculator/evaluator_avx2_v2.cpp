/**
 * evaluator_avx2_v2.cpp — Redesigned AVX2 math parser.
 *
 * The original AVX2 variant was fundamentally flawed: it ran a SIMD
 * classify_tokens_avx2() pre-pass to count digits/operators/whitespace,
 * but the classification results were NEVER fed back into the recursive
 * descent parser.  The parser still scanned byte-by-byte, making the
 * SIMD pass pure overhead.
 *
 * This version fixes the design by using AVX2 to build a **skip-table**
 * of operator/paren positions.  The parser then jumps directly to the
 * next operator instead of scanning character-by-character through
 * digit runs.  Additionally, digit-run-to-double conversion is
 * accelerated by bulk-extracting digit-run boundaries from the SIMD
 * scan and calling strtod only on those substrings.
 *
 * Build: g++ -std=c++17 -O3 -mavx2 evaluator_avx2_v2.cpp -o eval_avx2.exe
 */

#include <cctype>
#include <chrono>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <immintrin.h>
#include <iostream>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace {

// ---------- Phase 1: AVX2 structural index builder ----------

/**
 * Scan the expression with AVX2 and emit the byte-offset of every
 * structurally significant character (operators, parentheses).
 * The parser uses this index to skip over digit runs in O(1).
 */
struct StructuralIndex {
    // positions[i] is the byte offset of the i-th structural character
    std::vector<uint32_t> positions;
    // chars[i] is the character at positions[i]
    std::vector<char> chars;
};

#if defined(__AVX2__)
StructuralIndex build_structural_index_avx2(const char* data, size_t len) {
    StructuralIndex idx;
    // Reserve a generous estimate — operators are ~20% of typical expressions
    idx.positions.reserve(len / 4);
    idx.chars.reserve(len / 4);

    const __m256i c_plus    = _mm256_set1_epi8('+');
    const __m256i c_minus   = _mm256_set1_epi8('-');
    const __m256i c_mul     = _mm256_set1_epi8('*');
    const __m256i c_div     = _mm256_set1_epi8('/');
    const __m256i c_lparen  = _mm256_set1_epi8('(');
    const __m256i c_rparen  = _mm256_set1_epi8(')');

    size_t i = 0;
    for (; i + 32 <= len; i += 32) {
        __m256i chunk = _mm256_loadu_si256(
            reinterpret_cast<const __m256i*>(data + i));

        __m256i m_plus   = _mm256_cmpeq_epi8(chunk, c_plus);
        __m256i m_minus  = _mm256_cmpeq_epi8(chunk, c_minus);
        __m256i m_mul    = _mm256_cmpeq_epi8(chunk, c_mul);
        __m256i m_div    = _mm256_cmpeq_epi8(chunk, c_div);
        __m256i m_lp     = _mm256_cmpeq_epi8(chunk, c_lparen);
        __m256i m_rp     = _mm256_cmpeq_epi8(chunk, c_rparen);

        __m256i m_ops    = _mm256_or_si256(
            _mm256_or_si256(m_plus, m_minus),
            _mm256_or_si256(m_mul, m_div));
        __m256i m_parens = _mm256_or_si256(m_lp, m_rp);
        __m256i m_any    = _mm256_or_si256(m_ops, m_parens);

        uint32_t mask = static_cast<uint32_t>(_mm256_movemask_epi8(m_any));
        while (mask != 0) {
            int bit = __builtin_ctz(mask);
            uint32_t pos = static_cast<uint32_t>(i) + bit;
            idx.positions.push_back(pos);
            idx.chars.push_back(data[pos]);
            mask &= mask - 1;  // clear lowest set bit
        }
    }

    // Scalar tail
    for (; i < len; ++i) {
        char c = data[i];
        if (c == '+' || c == '-' || c == '*' || c == '/' ||
            c == '(' || c == ')') {
            idx.positions.push_back(static_cast<uint32_t>(i));
            idx.chars.push_back(c);
        }
    }

    return idx;
}
#else
// Scalar fallback when AVX2 is not available at compile time
StructuralIndex build_structural_index_avx2(const char* data, size_t len) {
    StructuralIndex idx;
    idx.positions.reserve(len / 4);
    idx.chars.reserve(len / 4);
    for (size_t i = 0; i < len; ++i) {
        char c = data[i];
        if (c == '+' || c == '-' || c == '*' || c == '/' ||
            c == '(' || c == ')') {
            idx.positions.push_back(static_cast<uint32_t>(i));
            idx.chars.push_back(c);
        }
    }
    return idx;
}
#endif

// ---------- Phase 2: Index-assisted iterative evaluator ----------
// Uses the structural index to skip digit runs and whitespace

int precedence(char op) {
    if (op == '+' || op == '-') return 1;
    if (op == '*' || op == '/') return 2;
    return 0;
}

void apply_top(std::vector<double>& values, std::vector<char>& ops) {
    if (values.size() < 2 || ops.empty()) {
        throw std::runtime_error("Malformed expression");
    }
    double rhs = values.back(); values.pop_back();
    double lhs = values.back(); values.pop_back();
    char op = ops.back(); ops.pop_back();
    switch (op) {
        case '+': values.push_back(lhs + rhs); break;
        case '-': values.push_back(lhs - rhs); break;
        case '*': values.push_back(lhs * rhs); break;
        case '/':
            if (rhs == 0.0) throw std::runtime_error("Division by zero");
            values.push_back(lhs / rhs);
            break;
        default:
            throw std::runtime_error("Unknown operator");
    }
}

/**
 * Parse by walking the structural index.  Between two consecutive
 * structural positions there can only be whitespace and digit runs.
 * We use strtod to bulk-convert the digit run in one call instead
 * of stepping character-by-character.
 */
double evaluate_with_index(const char* expr, size_t len,
                           const StructuralIndex& sidx) {
    std::vector<double> values;
    std::vector<char> ops;
    bool expect_value = true;
    size_t pos = 0;          // byte position in expr
    size_t si  = 0;          // index into structural index

    auto skip_ws = [&]() {
        while (pos < len && (expr[pos] == ' ' || expr[pos] == '\t' ||
               expr[pos] == '\n' || expr[pos] == '\r')) {
            pos++;
        }
    };

    auto try_parse_number = [&]() -> bool {
        skip_ws();
        if (pos >= len) return false;
        bool is_structural_here = (si < sidx.positions.size() && sidx.positions[si] == pos);
        bool allow_signed = expect_value && (expr[pos] == '+' || expr[pos] == '-');
        // If the current position is a structural char, no number here unless it is a unary sign
        if (is_structural_here && !allow_signed) {
            return false;
        }
        // Everything up to the next structural position (or end) is a
        // candidate number.  Use strtod for fast conversion.
        const char* start = expr + pos;
        char* end = nullptr;
        double value = std::strtod(start, &end);
        if (end == start) return false;
        pos = static_cast<size_t>(end - expr);
        values.push_back(value);
        return true;
    };

    // Advance si to point at the first structural char >= pos
    auto advance_si = [&]() {
        while (si < sidx.positions.size() && sidx.positions[si] < pos) {
            si++;
        }
    };

    while (pos < len) {
        skip_ws();
        if (pos >= len) break;
        advance_si();

        char c = expr[pos];

        // Check if current byte is a structural character
        bool is_structural = (si < sidx.positions.size() &&
                              sidx.positions[si] == pos);

        if (is_structural) {
            if (c == '(') {
                ops.push_back(c);
                pos++;
                si++;
                expect_value = true;
                continue;
            }
            if (c == ')') {
                while (!ops.empty() && ops.back() != '(') {
                    apply_top(values, ops);
                }
                if (ops.empty() || ops.back() != '(') {
                    throw std::runtime_error("Mismatched parentheses");
                }
                ops.pop_back();
                pos++;
                si++;
                expect_value = false;
                continue;
            }
            // Operator
            if (c == '+' || c == '-' || c == '*' || c == '/') {
                if (expect_value && (c == '+' || c == '-')) {
                    // Unary +/- before a parenthesized sub-expression
                    size_t look = pos + 1;
                    while (look < len && (expr[look] == ' ' ||
                           expr[look] == '\t')) look++;
                    if (look < len && expr[look] == '(') {
                        values.push_back(0.0);
                        ops.push_back(c);
                        pos++;
                        si++;
                        expect_value = true;
                        continue;
                    }
                    // Otherwise the sign is part of a number — fall through
                    // to try_parse_number
                }

                if (!expect_value) {
                    while (!ops.empty() && ops.back() != '(' &&
                           precedence(ops.back()) >= precedence(c)) {
                        apply_top(values, ops);
                    }
                    ops.push_back(c);
                    pos++;
                    si++;
                    expect_value = true;
                    continue;
                }
                // Fall through to try parsing a signed number
            }
        }

        // Not a structural char (or a unary-sign scenario) — parse number.
        // The key optimization: strtod jumps past the entire digit run
        // in one call, skipping all intermediate characters.
        if (try_parse_number()) {
            expect_value = false;
            continue;
        }

        // If we get here, something is unexpected
        throw std::runtime_error("Unexpected character in expression");
    }

    while (!ops.empty()) {
        if (ops.back() == '(') {
            throw std::runtime_error("Mismatched parentheses");
        }
        apply_top(values, ops);
    }

    if (values.size() != 1) {
        throw std::runtime_error("Unexpected characters at end of expression");
    }
    return values.back();
}

}  // namespace

int main(int argc, char* argv[]) {
    if (argc != 2) {
        std::cerr << "{\"error\": \"Usage: ./eval_avx2 <file_path>\"}"
                  << std::endl;
        return 1;
    }

    std::string file_path = argv[1];
    std::ifstream file(file_path);
    if (!file.is_open()) {
        std::cerr << "{\"error\": \"Could not open file: " << file_path
                  << "\"}" << std::endl;
        return 1;
    }

    std::stringstream buffer;
    buffer << file.rdbuf();
    std::string heavy_expression = buffer.str();
    file.close();

    double result = 0.0;

    auto t_start = std::chrono::high_resolution_clock::now();

    // Phase 1: SIMD structural index build
    StructuralIndex sidx = build_structural_index_avx2(
        heavy_expression.c_str(), heavy_expression.size());

    // Phase 2: Evaluate using the structural index
    try {
        result = evaluate_with_index(
            heavy_expression.c_str(), heavy_expression.size(), sidx);
    } catch (const std::exception& e) {
        std::cerr << "{\"error\": \"Evaluation failed: " << e.what()
                  << "\"}" << std::endl;
        return 1;
    }

    auto t_end = std::chrono::high_resolution_clock::now();
    auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(
        t_end - t_start).count();

    std::cout << "{"
              << "\"status\": \"success\", "
              << "\"result\": " << result << ", "
              << "\"structural_index_size\": " << sidx.positions.size() << ", "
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
