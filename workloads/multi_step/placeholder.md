# Multi-Step Workloads

- multi_step_prompt.txt chains DB -> math -> I/O tool calls.
- multi_step_prompt_plus_json.txt chains DB -> JSON -> math -> I/O tool calls.
- Use `max_tool_steps` >= 3 so the agent can execute each tool.