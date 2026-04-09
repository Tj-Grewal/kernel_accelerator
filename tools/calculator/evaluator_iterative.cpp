#include <cctype>
#include <chrono>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
int precedence(char op) {
    if (op == '+' || op == '-') {
        return 1;
    }
    if (op == '*' || op == '/') {
        return 2;
    }
    return 0;
}

void apply_top(std::vector<double>& values, std::vector<char>& ops) {
    if (values.size() < 2 || ops.empty()) {
        throw std::runtime_error("Malformed expression");
    }
    double rhs = values.back();
    values.pop_back();
    double lhs = values.back();
    values.pop_back();
    char op = ops.back();
    ops.pop_back();

    switch (op) {
        case '+':
            values.push_back(lhs + rhs);
            break;
        case '-':
            values.push_back(lhs - rhs);
            break;
        case '*':
            values.push_back(lhs * rhs);
            break;
        case '/':
            if (rhs == 0.0) {
                throw std::runtime_error("Division by zero");
            }
            values.push_back(lhs / rhs);
            break;
        default:
            throw std::runtime_error("Unknown operator");
    }
}

void skip_whitespace(const std::string& expr, size_t& pos) {
    while (pos < expr.size() && std::isspace(static_cast<unsigned char>(expr[pos]))) {
        pos++;
    }
}

bool is_operator(char c) {
    return c == '+' || c == '-' || c == '*' || c == '/';
}

bool parse_number(const std::string& expr, size_t& pos, double& value) {
    const char* start = expr.c_str() + pos;
    char* end = nullptr;
    value = std::strtod(start, &end);
    if (end == start) {
        return false;
    }
    pos = static_cast<size_t>(end - expr.c_str());
    return true;
}
}  // namespace

class IterativeEvaluator {
public:
    double evaluate(const std::string& expr) {
        std::vector<double> values;
        std::vector<char> ops;
        bool expect_value = true;
        size_t pos = 0;

        while (pos < expr.size()) {
            skip_whitespace(expr, pos);
            if (pos >= expr.size()) {
                break;
            }

            char c = expr[pos];
            if (c == '(') {
                ops.push_back(c);
                pos++;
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
                expect_value = false;
                continue;
            }

            if (is_operator(c)) {
                if (expect_value && (c == '+' || c == '-')) {
                    size_t look = pos + 1;
                    skip_whitespace(expr, look);
                    if (look < expr.size() && expr[look] == '(') {
                        values.push_back(0.0);
                        ops.push_back(c);
                        pos++;
                        expect_value = true;
                        continue;
                    }
                }

                while (!ops.empty() && ops.back() != '(' && precedence(ops.back()) >= precedence(c)) {
                    apply_top(values, ops);
                }
                ops.push_back(c);
                pos++;
                expect_value = true;
                continue;
            }

            double value = 0.0;
            if (!parse_number(expr, pos, value)) {
                throw std::runtime_error("Expected a number");
            }
            values.push_back(value);
            expect_value = false;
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
};

int main(int argc, char* argv[]) {
    if (argc != 2) {
        std::cerr << "{\"error\": \"Usage: ./eval_iterative <file_path>\"}" << std::endl;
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

    IterativeEvaluator eval;
    double result = 0.0;

    auto t_start = std::chrono::high_resolution_clock::now();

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
