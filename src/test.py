import time
from pathlib import Path

import requests

API_URL = "http://localhost:2000/generate"
DEFAULT_TIMEOUT_SECONDS = 600
PROMPT_DIR = Path(__file__).resolve().parent.parent / "workloads" / "multi_step"
MULTI_STEP_PROMPT_PATH = PROMPT_DIR / "multi_step_prompt.txt"
MULTI_STEP_PROMPT_PLUS_JSON_PATH = PROMPT_DIR / "multi_step_prompt_plus_json.txt"


def load_prompt(path: Path, fallback: str) -> str:
    if path.exists():
        return path.read_text(encoding="utf-8")
    return fallback


def run_test(
    test_name: str,
    prompt: str,
    max_tokens: int,
    max_tool_steps: int = 1,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    tool_variants: dict | None = None,
    pipeline_mode: str = "llm",
    tool_plan: list | None = None,
    tool_profile_mode: str = "direct",
) -> None:
    print(f"\n--- Running {test_name} ---")
    payload = {
        "prompt": prompt,
        "max_new_tokens": max_tokens,
        "temperature": 0.0,
        "test_name": test_name,
        "max_tool_steps": max_tool_steps,
        "pipeline_mode": pipeline_mode,
        "tool_profile_mode": tool_profile_mode,
    }
    if tool_variants:
        payload["tool_variants"] = tool_variants
    if tool_plan:
        payload["tool_plan"] = tool_plan

    try:
        response = requests.post(API_URL, json=payload, timeout=timeout)
    except requests.RequestException as exc:
        print(f"Request failed: {exc}")
        return

    if response.status_code == 200:
        response_json = response.json()
        print(f"metrics_valid: {response_json.get('metrics_valid')}")
        print(f"Response: {response_json.get('response', '')[:160]}...")
    else:
        print(f"Error: {response.status_code} - {response.text}")


if __name__ == "__main__":
    # ==========================================
    # TEST 1: The Baseline (Minimal CPU Overhead)
    # ==========================================
    # print("Sending warmup request to clear FastAPI cold-start noise...")
    # requests.post(API_URL, json={"prompt": "warmup", "max_new_tokens": 1, "temperature": 0.0})
    # time.sleep(1)

    # short_prompt = "Say the word 'Hi'."
    # run_test("Test 1: Low CPU Baseline", short_prompt, max_tokens=5)

    # Give the server a second to breathe and flush caches
    # time.sleep(2)

    # ==========================================
    # TEST 2: The Stress Test (High CPU Overhead)
    # ==========================================
    # massive_log_data = "Error 404: File not found at /var/www/html/index.php. " * 300
    # long_prompt = f"Summarize this log data:\n\n{massive_log_data}\n\nSummary:"
    # run_test("Test 2: High CPU Tokenizer Stress", long_prompt, max_tokens=50)

    # ==========================================
    # TEST 3: Math evaluator tool call
    # ==========================================
    # agentic_prompt = "I have a math stress workload saved at 'workloads/single_step/math_stress_payload.txt'. Please evaluate it for me."
    # run_test("Test 3: Agentic Tool Call", agentic_prompt, max_tokens=100)

    # ==========================================
    # TEST 4: File system I/O walk
    # ==========================================
    # io_prompt = "I need to analyze an I/O bound directory. Please walk the directory at 'workloads/single_step/mock_fs_payload' and tell me what you find."
    # run_test("Test 4: I/O Walker Tool Call", io_prompt, max_tokens=100)

    # ==========================================
    # TEST 5: DB Memory-Bound Tool Call
    # ==========================================
    # db_prompt = "I need to analyze our server logs for issues. Please query the database located at 'workloads/single_step/mock_db_payload.db' and find the critical errors."
    # run_test("Test 5: DB Memory-Bound Tool Call", db_prompt, max_tokens=100)

    # ==========================================
    # TEST 6: Multi-Step Workflow
    # ==========================================
    multi_step_prompt = load_prompt(
        MULTI_STEP_PROMPT_PLUS_JSON_PATH,
        (
            "You are an agent. Use tools in order: query_database, parse_json_payload, "
            "evaluate_math_file, walk_directory. Finish with a short summary."
        ),
    )
    run_test(
        "Test 20: Multi-Step + JSON",
        multi_step_prompt,
        max_tokens=120,
        max_tool_steps=4,
    )

    # Example: Run the DB scan prefetch variant
    # run_test(
    #     "Test 7: DB Scan Prefetch",
    #     db_prompt,
    #     max_tokens=80,
    #     max_tool_steps=1,
    #     tool_variants={"query_database": "prefetch64"},
    # )

    # Example: Run the DB blocked scan variant
    # run_test(
    #     "Test 8: DB Scan Blocked16k",
    #     db_prompt,
    #     max_tokens=80,
    #     max_tool_steps=1,
    #     tool_variants={"query_database": "block16k"},
    # )

    # Example: JSON parsing tool call
    # json_prompt = "Parse the JSON payload at 'workloads/single_step/json_stress_payload.json' and summarize the structure."
    # run_test("Test 9: JSON Parse", json_prompt, max_tokens=80)

    # Example: JSON parsing AVX2 variant
    # run_test(
    #     "Test 10: JSON Parse AVX2",
    #     json_prompt,
    #     max_tokens=80,
    #     tool_variants={"parse_json_payload": "avx2"},
    # )

    # Example: Iterative math variant
    # run_test(
    #     "Test 11: Math Iterative",
    #     agentic_prompt,
    #     max_tokens=80,
    #     tool_variants={"evaluate_math_file": "iterative"},
    # )

    # Example: Direct pipeline (zero-copy) without LLM tool routing
    # direct_plan = [
    #     {"name": "query_database", "args": {"db_path": "workloads/single_step/mock_db_payload.db"}},
    #     {"name": "parse_json_payload", "args": {"file_path": "workloads/single_step/json_stress_payload.json"}},
    #     {"name": "evaluate_math_file", "args": {"file_path": "workloads/single_step/math_stress_payload.txt"}},
    #     {"name": "walk_directory", "args": {"dir_path": "workloads/single_step/mock_fs_payload"}},
    # ]
    # run_test(
    #     "Test 12: Direct Pipeline",
    #     "Direct pipeline run",
    #     max_tokens=10,
    #     max_tool_steps=4,
    #     pipeline_mode="direct",
    #     tool_plan=direct_plan,
    # )