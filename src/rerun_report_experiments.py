from pathlib import Path
import argparse

import requests

API_URL = "http://localhost:2000/generate"
PROMPT_PATH = Path(__file__).resolve().parent.parent / "workloads" / "multi_step" / "multi_step_prompt_plus_json.txt"


def post(payload: dict) -> None:
    response = requests.post(API_URL, json=payload, timeout=900)
    response.raise_for_status()
    data = response.json()
    print(f"{payload['test_name']}: metrics_valid={data.get('metrics_valid')}")


def run_multistep(prompt: str, max_new_tokens: int, test_name: str, repeats: int = 3) -> None:
    payload = {
        "prompt": prompt,
        "max_new_tokens": max_new_tokens,
        "temperature": 0.0,
        "test_name": test_name,
        "max_tool_steps": 4,
        "pipeline_mode": "llm",
        "tool_profile_mode": "direct",
    }
    for _ in range(repeats):
        post(payload)


def run_direct_pipeline(test_name: str, repeats: int = 3) -> None:
    plan = [
        {"name": "query_database", "args": {"db_path": "workloads/single_step/mock_db_payload.db"}},
        {"name": "parse_json_payload", "args": {"file_path": "workloads/single_step/json_stress_payload.json"}},
        {"name": "evaluate_math_file", "args": {"file_path": "workloads/single_step/math_stress_payload.txt"}},
        {"name": "walk_directory", "args": {"dir_path": "workloads/single_step/mock_fs_payload"}},
    ]
    payload = {
        "prompt": "Direct pipeline run",
        "max_new_tokens": 10,
        "temperature": 0.0,
        "test_name": test_name,
        "max_tool_steps": 4,
        "pipeline_mode": "direct",
        "tool_plan": plan,
        "tool_profile_mode": "direct",
    }
    for _ in range(repeats):
        post(payload)


def main() -> None:
    parser = argparse.ArgumentParser(description="Rerun report-grade multi-step and direct-pipeline experiments")
    parser.add_argument("--repeats", type=int, default=3, help="Repeats per experiment")
    parser.add_argument("--token120", type=int, default=120, help="max_new_tokens for canonical multi-step")
    parser.add_argument("--token24", type=int, default=24, help="max_new_tokens for low-token multi-step")
    args = parser.parse_args()

    prompt = PROMPT_PATH.read_text(encoding="utf-8")

    run_multistep(
        prompt=prompt,
        max_new_tokens=args.token120,
        test_name="ReportFinal LLM MultiStep Token120",
        repeats=args.repeats,
    )

    run_multistep(
        prompt=prompt,
        max_new_tokens=args.token24,
        test_name="ReportFinal LLM MultiStep Token24",
        repeats=args.repeats,
    )

    run_direct_pipeline(
        test_name="ReportFinal Direct Pipeline",
        repeats=args.repeats,
    )


if __name__ == "__main__":
    main()
