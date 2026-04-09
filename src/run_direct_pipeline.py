from test import run_test

plan = [
    {"name": "query_database", "args": {"db_path": "workloads/single_step/mock_db_payload.db"}},
    {"name": "parse_json_payload", "args": {"file_path": "workloads/single_step/json_stress_payload.json"}},
    {"name": "evaluate_math_file", "args": {"file_path": "workloads/single_step/math_stress_payload.txt"}},
    {"name": "walk_directory", "args": {"dir_path": "workloads/single_step/mock_fs_payload"}},
]

for _ in range(3):
    run_test(
        "Test 21: Direct Pipeline",
        "Direct pipeline run",
        max_tokens=10,
        max_tool_steps=4,
        pipeline_mode="direct",
        tool_plan=plan,
        tool_profile_mode="direct",
    )
