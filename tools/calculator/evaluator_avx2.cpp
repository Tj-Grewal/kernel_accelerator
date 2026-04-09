#include <chrono>
#include <cctype>
#include <fstream>
#include <immintrin.h>
#include <iostream>
#include <sstream>
#include <stdexcept>
#include <string>

namespace {
struct TokenCounts {
    long long digits = 0;
    long long operators = 0;
    long long parens = 0;
    long long dots = 0;
    long long whitespace = 0;
    long long other = 0;
};

#if defined(__AVX2__)
TokenCounts classify_tokens_avx2(const std::string& expr) {
    TokenCounts counts;
    const unsigned char* data = reinterpret_cast<const unsigned char*>(expr.data());
    const size_t len = expr.size();
    size_t i = 0;

    const __m256i c_space = _mm256_set1_epi8(' ');
    const __m256i c_tab = _mm256_set1_epi8('\t');
    const __m256i c_newline = _mm256_set1_epi8('\n');
    const __m256i c_cr = _mm256_set1_epi8('\r');
    const __m256i c_plus = _mm256_set1_epi8('+');
    const __m256i c_minus = _mm256_set1_epi8('-');
    const __m256i c_mul = _mm256_set1_epi8('*');
    const __m256i c_div = _mm256_set1_epi8('/');
    const __m256i c_lparen = _mm256_set1_epi8('(');
    const __m256i c_rparen = _mm256_set1_epi8(')');
    const __m256i c_dot = _mm256_set1_epi8('.');
    const __m256i c_zero = _mm256_set1_epi8('0' - 1);
    const __m256i c_nine = _mm256_set1_epi8('9' + 1);

    for (; i + 32 <= len; i += 32) {
        __m256i chunk = _mm256_loadu_si256(reinterpret_cast<const __m256i*>(data + i));

        __m256i ge_zero = _mm256_cmpgt_epi8(chunk, c_zero);
        __m256i le_nine = _mm256_cmpgt_epi8(c_nine, chunk);
        __m256i is_digit = _mm256_and_si256(ge_zero, le_nine);

        __m256i is_space = _mm256_cmpeq_epi8(chunk, c_space);
        __m256i is_tab = _mm256_cmpeq_epi8(chunk, c_tab);
        __m256i is_nl = _mm256_cmpeq_epi8(chunk, c_newline);
        __m256i is_cr = _mm256_cmpeq_epi8(chunk, c_cr);
        __m256i is_ws = _mm256_or_si256(_mm256_or_si256(is_space, is_tab), _mm256_or_si256(is_nl, is_cr));

        __m256i is_plus = _mm256_cmpeq_epi8(chunk, c_plus);
        __m256i is_minus = _mm256_cmpeq_epi8(chunk, c_minus);
        __m256i is_mul = _mm256_cmpeq_epi8(chunk, c_mul);
        __m256i is_div = _mm256_cmpeq_epi8(chunk, c_div);
        __m256i is_op = _mm256_or_si256(_mm256_or_si256(is_plus, is_minus), _mm256_or_si256(is_mul, is_div));

        __m256i is_lp = _mm256_cmpeq_epi8(chunk, c_lparen);
        __m256i is_rp = _mm256_cmpeq_epi8(chunk, c_rparen);
        __m256i is_paren = _mm256_or_si256(is_lp, is_rp);

        __m256i is_dot = _mm256_cmpeq_epi8(chunk, c_dot);

        int digit_mask = _mm256_movemask_epi8(is_digit);
        int ws_mask = _mm256_movemask_epi8(is_ws);
        int op_mask = _mm256_movemask_epi8(is_op);
        int paren_mask = _mm256_movemask_epi8(is_paren);
        int dot_mask = _mm256_movemask_epi8(is_dot);

        counts.digits += __builtin_popcount(digit_mask);
        counts.whitespace += __builtin_popcount(ws_mask);
        counts.operators += __builtin_popcount(op_mask);
        counts.parens += __builtin_popcount(paren_mask);
        counts.dots += __builtin_popcount(dot_mask);

        int any_mask = digit_mask | ws_mask | op_mask | paren_mask | dot_mask;
        counts.other += 32 - __builtin_popcount(any_mask);
    }

    for (; i < len; ++i) {
        unsigned char ch = data[i];
        if (std::isdigit(ch)) {
            counts.digits++;
        } else if (ch == '+' || ch == '-' || ch == '*' || ch == '/') {
            counts.operators++;
        } else if (ch == '(' || ch == ')') {
            counts.parens++;
        } else if (ch == '.') {
            counts.dots++;
        } else if (std::isspace(ch)) {
            counts.whitespace++;
        } else {
            counts.other++;
        }
    }

    return counts;
}
#else
TokenCounts classify_tokens_avx2(const std::string& expr) {
    TokenCounts counts;
    for (unsigned char ch : expr) {
        if (std::isdigit(ch)) {
            counts.digits++;
        } else if (ch == '+' || ch == '-' || ch == '*' || ch == '/') {
            counts.operators++;
        } else if (ch == '(' || ch == ')') {
            counts.parens++;
        } else if (ch == '.') {
            counts.dots++;
        } else if (std::isspace(ch)) {
            counts.whitespace++;
        } else {
            counts.other++;
        }
    }
    return counts;
}
#endif
}  // namespace

class Evaluator {
private:
    std::string expr;
    size_t pos = 0;

    void skipWhitespace() {
        while (pos < expr.length() && std::isspace(static_cast<unsigned char>(expr[pos]))) {
            pos++;
        }
    }

    double parseNumber() {
        skipWhitespace();
        size_t start = pos;
        while (pos < expr.length() && (std::isdigit(static_cast<unsigned char>(expr[pos])) || expr[pos] == '.')) {
            pos++;
        }
        if (start == pos) {
            throw std::runtime_error("Expected a number");
        }
        return std::stod(expr.substr(start, pos - start));
    }

    double parseFactor() {
        skipWhitespace();
        if (pos < expr.length() && expr[pos] == '(') {
            pos++;
            double val = parseExpression();
            skipWhitespace();
            if (pos >= expr.length() || expr[pos] != ')') {
                throw std::runtime_error("Mismatched parentheses");
            }
            pos++;
            return val;
        }
        return parseNumber();
    }

    double parseTerm() {
        double val = parseFactor();
        while (true) {
            skipWhitespace();
            if (pos < expr.length() && expr[pos] == '*') {
                pos++;
                val *= parseFactor();
            } else if (pos < expr.length() && expr[pos] == '/') {
                pos++;
                double divisor = parseFactor();
                if (divisor == 0) {
                    throw std::runtime_error("Division by zero");
                }
                val /= divisor;
            } else {
                break;
            }
        }
        return val;
    }

    double parseExpression() {
        double val = parseTerm();
        while (true) {
            skipWhitespace();
            if (pos < expr.length() && expr[pos] == '+') {
                pos++;
                val += parseTerm();
            } else if (pos < expr.length() && expr[pos] == '-') {
                pos++;
                val -= parseTerm();
            } else {
                break;
            }
        }
        return val;
    }

public:
    double evaluate(const std::string& expression) {
        expr = expression;
        pos = 0;
        double result = parseExpression();
        skipWhitespace();
        if (pos < expr.length()) {
            throw std::runtime_error("Unexpected characters at end of expression");
        }
        return result;
    }
};

int main(int argc, char* argv[]) {
    if (argc != 2) {
        std::cerr << "{\"error\": \"Usage: ./eval_avx2 <file_path>\"}" << std::endl;
        return 1;
    }

    std::string file_path = argv[1];
    std::ifstream file(file_path);

    if (!file.is_open()) {
        std::cerr << "{\"error\": \"Could not open file: " << file_path << "\"}" << std::endl;
        return 1;
    }

    std::stringstream buffer;
    buffer << file.rdbuf();
    std::string heavy_expression = buffer.str();
    file.close();

    Evaluator eval;
    double result = 0.0;

    auto t_start = std::chrono::high_resolution_clock::now();

    TokenCounts counts = classify_tokens_avx2(heavy_expression);
    try {
        result = eval.evaluate(heavy_expression);
    } catch (const std::exception& e) {
        std::cerr << "{\"error\": \"Evaluation failed: " << e.what() << "\"}" << std::endl;
        return 1;
    }

    auto t_end = std::chrono::high_resolution_clock::now();
    auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(t_end - t_start).count();

    std::cout << "{"
              << "\"status\": \"success\", "
              << "\"result\": " << result << ", "
              << "\"token_counts\": {"
              << "\"digits\": " << counts.digits << ", "
              << "\"operators\": " << counts.operators << ", "
              << "\"parens\": " << counts.parens << ", "
              << "\"dots\": " << counts.dots << ", "
              << "\"whitespace\": " << counts.whitespace << ", "
              << "\"other\": " << counts.other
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
