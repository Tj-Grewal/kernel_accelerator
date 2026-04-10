import csv
import json
import os
import re
import sqlite3
import subprocess
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import torch
import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from transformers import AutoModelForCausalLM, AutoTokenizer

try:
    from speculative_tool_preexec import SpeculativeToolExecutor
except Exception:
    SpeculativeToolExecutor = None

try:
    # Linux-only PMU backend. On Windows this import usually fails.
    from pypapi import events, papi_low as papi
    from pypapi.exceptions import PapiNoEventError

    papi.library_init()
    PAPI_AVAILABLE = True
except Exception:
    events = None
    papi = None
    PapiNoEventError = RuntimeError
    PAPI_AVAILABLE = False

model = None
tokenizer = None
SERVER_STARTED_AT = None
LAST_RUN: Dict[str, object] = {
    "status": "no-runs-yet",
}

# disable background threading in the tokenizer
# force the CPU to do all work on one thread, so PAPI can measure it accurately
os.environ["TOKENIZERS_PARALLELISM"] = "false"

if PAPI_AVAILABLE:
    # PAPI_L3_TCM represents LLC misses on most modern x86 architectures.
    EVENTS_TO_TRACK = [
        events.PAPI_TOT_CYC,
        events.PAPI_TOT_INS,
        events.PAPI_BR_MSP,
        events.PAPI_L3_TCM,
    ]
else:
    EVENTS_TO_TRACK = []


class CounterBackend:
    """Cross-platform counter backend with PAPI on Linux and timer fallback elsewhere."""

    def __init__(self) -> None:
        self._evs = None

    def create(self) -> Optional[object]:
        if not PAPI_AVAILABLE:
            return None
        self._evs = papi.create_eventset()
        papi.add_events(self._evs, EVENTS_TO_TRACK)
        return self._evs

    def start(self, evs: Optional[object]) -> None:
        if evs is not None:
            papi.start(evs)

    def stop(self, evs: Optional[object]) -> Dict[str, int]:
        if evs is None:
            return {
                "cycles": 0,
                "instructions": 0,
                "branch_misses": 0,
                "l3_misses": 0,
            }

        values = papi.stop(evs)
        return {
            "cycles": values[0],
            "instructions": values[1],
            "branch_misses": values[2],
            "l3_misses": values[3],
        }

    def cleanup(self, evs: Optional[object]) -> None:
        if evs is not None:
            papi.cleanup_eventset(evs)
            papi.destroy_eventset(evs)


COUNTER_BACKEND = CounterBackend()
STRICT_METRICS_MODE = True


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Everything in here runs ONCE when the server starts
    It loads the model into the GPU and keeps it there until you stop the server
    """
    global model, tokenizer, SERVER_STARTED_AT
    model_id = "Qwen/Qwen2.5-7B-Instruct"
    print(f"Loading {model_id}...")

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA is required. Install a CUDA-enabled PyTorch build and retry.")

    tokenizer = AutoTokenizer.from_pretrained(model_id)
    # 14GB+ neural network into the GPU's VRAM
    model = AutoModelForCausalLM.from_pretrained(
        model_id,
        torch_dtype=torch.float16,  # half-precision to save 50% VRAM
        attn_implementation="sdpa"  # optimized scaled dot product attention
    )
    model.to("cuda")
    
    # Warm up the model
    # prevents the initial first-run allocation lag from ruining data rows
    print("Warming up the GPU...")
    dummy_input = tokenizer("Hello", return_tensors="pt").to("cuda")
    with torch.no_grad():
        model.generate(**dummy_input, max_new_tokens=10)
    SERVER_STARTED_AT = time.time()
    print(f"Model successfully loaded on {model.device} and ready for queries!")
    yield   # server stays alive and accepts requetss


    print("Shutting down and clearing VRAM...")
    torch.cuda.empty_cache()

ROOT_DIR = Path(__file__).resolve().parent.parent
RESULTS_DIR = ROOT_DIR / "results"
TOOLS_DIR = ROOT_DIR / "tools"
UPROF_CONFIG_FILE = ROOT_DIR / "profiling" / "uprof_pmu_windows.xml"
UPROF_PCM_PATH = Path("C:/Program Files/AMD/AMDuProf/bin/AMDuProfPcm.exe")
UPROF_TIMEOUT_SECONDS = 120
TOOL_TIMEOUT_SECONDS = 180

RESULTS_DIR.mkdir(parents=True, exist_ok=True)
CSV_FILE = RESULTS_DIR / "cpu_profiling_log.csv"
INVALID_CSV_FILE = RESULTS_DIR / "cpu_profiling_invalid.csv"
MULTI_STEP_CSV_FILE = RESULTS_DIR / "cpu_profiling_multistep.csv"
PIPELINE_CSV_FILE = RESULTS_DIR / "cpu_profiling_pipeline.csv"


def resolve_tool_binary(relative_path_without_ext: str) -> str:
    binary_name = relative_path_without_ext + (".exe" if os.name == "nt" else "")
    return str((TOOLS_DIR / binary_name).resolve())


def infer_tool_from_prompt(prompt: str) -> Tuple[str, Dict[str, str]]:
    """Best-effort fallback when model tool JSON is truncated or malformed."""
    db_match = re.search(r"([\w./-]+\.db)", prompt)
    if db_match:
        return "query_database", {"db_path": db_match.group(1)}

    json_match = re.search(r"([\w./-]+\.json)", prompt)
    if json_match:
        return "parse_json_payload", {"file_path": json_match.group(1)}

    txt_match = re.search(r"([\w./-]+\.txt)", prompt)
    if txt_match:
        return "evaluate_math_file", {"file_path": txt_match.group(1)}

    dir_match = re.search(r"([\w./-]+mock_fs_payload[\w./-]*)", prompt)
    if dir_match:
        return "walk_directory", {"dir_path": dir_match.group(1)}

    return "", {}


def build_tool_plan_from_prompt(prompt: str) -> List[Dict[str, Dict[str, str]]]:
    """Extract a multi-step tool plan from prompt hints."""
    plan: List[Dict[str, Dict[str, str]]] = []

    db_match = re.search(r"([\w./-]+\.db)", prompt)
    json_match = re.search(r"([\w./-]+\.json)", prompt)
    txt_match = re.search(r"([\w./-]+\.txt)", prompt)
    dir_match = re.search(r"([\w./-]+mock_fs_payload[\w./-]*)", prompt)

    if db_match:
        plan.append({"name": "query_database", "args": {"db_path": db_match.group(1)}})
    if json_match:
        plan.append({"name": "parse_json_payload", "args": {"file_path": json_match.group(1)}})
    if txt_match:
        plan.append({"name": "evaluate_math_file", "args": {"file_path": txt_match.group(1)}})
    if dir_match:
        plan.append({"name": "walk_directory", "args": {"dir_path": dir_match.group(1)}})

    return plan


TOOL_NAME_ALIASES = (
    "evaluate_math_file",
    "walk_directory",
    "query_database",
    "parse_json_payload",
)


def _extract_tool_json(response_text: str) -> Optional[str]:
    tagged = re.search(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", response_text, re.DOTALL)
    if tagged:
        return tagged.group(1)

    raw = re.search(r"\{.*?\}", response_text, re.DOTALL)
    if raw:
        return raw.group(0)

    return None


def extract_tool_request(response_text: str, prompt: str) -> Tuple[str, Dict[str, str], bool]:
    """Parse a tool call from model output. Returns (tool_name, args, used_prompt_fallback)."""
    tool_name = ""
    args: Dict[str, str] = {}
    parse_fallback_used = False

    payload = _extract_tool_json(response_text)
    if payload:
        try:
            tool_req = json.loads(payload)
            tool_name = tool_req.get("name", "")

            args_obj = tool_req.get("arguments", {})
            if isinstance(args_obj, str):
                args_obj = json.loads(args_obj)
            if isinstance(args_obj, dict):
                args = {str(k): str(v) for k, v in args_obj.items()}
        except json.JSONDecodeError:
            print(">>> [TOOL PARSE WARNING] Model emitted malformed tool JSON; trying prompt-based fallback.")

    if not tool_name:
        for candidate in TOOL_NAME_ALIASES:
            if candidate in response_text:
                tool_name = candidate
                break

    if not tool_name:
        tool_name, args = infer_tool_from_prompt(prompt)
        if tool_name:
            parse_fallback_used = True
            print(f">>> [TOOL PARSE FALLBACK] Inferred tool '{tool_name}' from prompt.")

    return tool_name, args, parse_fallback_used


TOOL_VARIANT_BINARIES = {
    "evaluate_math_file": {
        "baseline": "calculator/eval_baseline",
        "avx2": "calculator/eval_avx2",
        "iterative": "calculator/eval_iterative",
    },
    "parse_json_payload": {
        "baseline": "json_parser/json_parse_baseline",
        "avx2": "json_parser/json_parse_avx2",
    },
    "query_database": {
        "baseline": "db_retrieval/db_lookup_baseline",
        "scan": "db_retrieval/db_lookup_scan_baseline",
        "block4k": "db_retrieval/db_lookup_scan_blocked4k",
        "block16k": "db_retrieval/db_lookup_scan_blocked16k",
        "block64k": "db_retrieval/db_lookup_scan_blocked64k",
        "prefetch": "db_retrieval/db_lookup_scan_prefetch32",
        "prefetch32": "db_retrieval/db_lookup_scan_prefetch32",
        "prefetch64": "db_retrieval/db_lookup_scan_prefetch64",
        "prefetch128": "db_retrieval/db_lookup_scan_prefetch128",
        "prefetch256": "db_retrieval/db_lookup_scan_prefetch256",
    }
}



def _extract_uprof_metric(output: str, metric_name: str) -> int:
    pattern = rf"^{re.escape(metric_name)},([0-9.]+)"
    match = re.search(pattern, output, re.MULTILINE)
    if not match:
        return 0
    return int(float(match.group(1)))


def run_tool_with_uprof(binary_path: str, target_path: str) -> Tuple[str, Dict[str, int], str, float]:
    """Run a tool under AMD uProf and return tool JSON output + PMU metrics."""
    cmd = [
        str(UPROF_PCM_PATH),
        "-r",
        "-i",
        str(UPROF_CONFIG_FILE.resolve()),
        "-C",
        "-d",
        "5",
        "-c",
        "core=0",
        "--",
        binary_path,
        target_path,
    ]

    t0 = time.perf_counter()
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False,
            timeout=UPROF_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        return "", {"cycles": 0, "instructions": 0, "branch_misses": 0, "l3_misses": 0}, (
            f"AMDuProf timeout after {exc.timeout}s"
        ), 0.0
    uprof_wall_ms = (time.perf_counter() - t0) * 1000
    combined = (result.stdout or "") + "\n" + (result.stderr or "")

    tool_output = ""
    for line in combined.splitlines():
        stripped = line.strip()
        if stripped.startswith("{") and '"status"' in stripped:
            tool_output = stripped
            break

    metrics = {
        "cycles": _extract_uprof_metric(combined, "CPU Cycles"),
        "instructions": _extract_uprof_metric(combined, "Retired Instructions"),
        "branch_misses": _extract_uprof_metric(combined, "Branch Mispredictions"),
        "l3_misses": _extract_uprof_metric(combined, "L3 Miss"),
    }
    return tool_output, metrics, result.stderr or "", uprof_wall_ms


def _run_tool_direct(binary_path: str, absolute_target: str) -> Tuple[str, float, str]:
    t0 = time.perf_counter()
    try:
        result = subprocess.run(
            [binary_path, absolute_target],
            capture_output=True,
            text=True,
            check=False,
            timeout=TOOL_TIMEOUT_SECONDS,
        )
        if result.stderr:
            print(f">>> [C++ STDERR ERROR]: {result.stderr.strip()}")
        tool_output_str = result.stdout.strip()
    except subprocess.TimeoutExpired:
        tool_output_str = json.dumps(
            {
                "status": "error",
                "error": f"Tool timed out after {TOOL_TIMEOUT_SECONDS}s",
            }
        )
        print(f">>> [TOOL TIMEOUT] Direct tool execution timed out after {TOOL_TIMEOUT_SECONDS}s")

    tool_wall_ms = (time.perf_counter() - t0) * 1000
    return tool_output_str, tool_wall_ms, ""


def run_db_query_fallback(db_file: str) -> str:
    """Fallback DB tool path for Windows environments without sqlite3 dev headers."""
    t_start = time.perf_counter()
    conn = sqlite3.connect(db_file)
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT COUNT(*), SUM(LENGTH(log_message)) "
            "FROM server_logs WHERE log_message LIKE '%CRITICAL ERROR%';"
        )
        row = cur.fetchone() or (0, 0)
        match_count = int(row[0] or 0)
        total_bytes_scanned = int(row[1] or 0)
    finally:
        conn.close()

    ns = int((time.perf_counter() - t_start) * 1_000_000_000)
    return json.dumps(
        {
            "status": "success",
            "result": f"Found {match_count} critical errors. Scanned {total_bytes_scanned} bytes of match data.",
            "metrics": {
                "wall_ns": ns,
                "cycles": 0,
                "instructions": 0,
                "branch_misses": 0,
                "l3_misses": 0,
            },
            "metrics_source": "wall_clock",
        }
    )


def _resolve_tool_binary(tool_name: str, tool_variants: Optional[Dict[str, str]]) -> str:
    if tool_variants and tool_name in tool_variants:
        variant = tool_variants.get(tool_name, "").strip()
        variant_map = TOOL_VARIANT_BINARIES.get(tool_name, {})
        if variant in variant_map:
            return resolve_tool_binary(variant_map[variant])

    if tool_name == "evaluate_math_file":
        return resolve_tool_binary("calculator/eval_baseline")
    if tool_name == "parse_json_payload":
        return resolve_tool_binary("json_parser/json_parse_baseline")
    if tool_name == "walk_directory":
        return resolve_tool_binary("io_walker/io_walker_baseline")
    if tool_name == "query_database":
        return resolve_tool_binary("db_retrieval/db_lookup_baseline")
    return ""


def _resolve_tool_target(tool_name: str, args: Dict[str, str]) -> str:
    if tool_name == "evaluate_math_file":
        return args.get("file_path", "")
    if tool_name == "parse_json_payload":
        return args.get("file_path", "")
    if tool_name == "walk_directory":
        return args.get("dir_path", "")
    if tool_name == "query_database":
        return args.get("db_path", "")
    return ""


def run_tool(
    tool_name: str,
    args: Dict[str, str],
    tool_variants: Optional[Dict[str, str]] = None,
    tool_profile_mode: str = "direct",
) -> Tuple[str, Optional[Dict[str, int]], str, float, str, float]:
    binary_path = _resolve_tool_binary(tool_name, tool_variants)
    target_path = _resolve_tool_target(tool_name, args)
    tool_variant = "baseline"

    if tool_variants and tool_name in tool_variants:
        candidate = tool_variants.get(tool_name, "baseline").strip() or "baseline"
        if candidate in TOOL_VARIANT_BINARIES.get(tool_name, {}):
            tool_variant = candidate

    if not binary_path or not target_path:
        return "", None, target_path, 0.0, tool_variant, 0.0

    absolute_target = str((ROOT_DIR / target_path).resolve())
    tool_output_str = ""
    cpp_metrics = None
    tool_wall_ms = 0.0
    uprof_wall_ms = 0.0
    use_uprof = False
    profile_mode = (tool_profile_mode or "direct").strip().lower()
    if profile_mode not in {"direct", "uprof"}:
        profile_mode = "direct"

    if os.path.exists(binary_path):
        use_uprof = (
            profile_mode == "uprof"
            and os.name == "nt"
            and UPROF_PCM_PATH.exists()
            and UPROF_CONFIG_FILE.exists()
        )

        if use_uprof:
            print(
                f">>> [DEBUG] Running tool with AMDuProf (timeout={UPROF_TIMEOUT_SECONDS}s): {binary_path} {absolute_target}"
            )
            tool_output_str, uprof_metrics, uprof_stderr, uprof_wall_ms = run_tool_with_uprof(
                binary_path, absolute_target
            )
            tool_wall_ms = uprof_wall_ms
            if uprof_stderr.strip():
                print(f">>> [UPROF STDERR]: {uprof_stderr.strip()}")
            if any(v > 0 for v in uprof_metrics.values()):
                cpp_metrics = uprof_metrics

            # If AMDuProf failed to capture output, fall back to a direct run for results.
            if not tool_output_str:
                tool_output_str, tool_wall_ms, _ = _run_tool_direct(binary_path, absolute_target)
        else:
            print(
                f">>> [DEBUG] Running tool directly (timeout={TOOL_TIMEOUT_SECONDS}s): {binary_path} {absolute_target}"
            )
            tool_output_str, tool_wall_ms, _ = _run_tool_direct(binary_path, absolute_target)
    elif tool_name == "query_database":
        print(">>> [FALLBACK] DB executable not found; using Python sqlite3 fallback.")
        t0 = time.perf_counter()
        tool_output_str = run_db_query_fallback(absolute_target)
        tool_wall_ms = (time.perf_counter() - t0) * 1000
    else:
        print(f">>> [TOOL ERROR] Missing executable: {binary_path}")

    if not tool_output_str:
        print(">>> [TOOL ERROR] C++ stdout was completely empty.")
    else:
        try:
            cpp_data = json.loads(tool_output_str)
            if cpp_data.get("status") == "success":
                if not cpp_metrics:
                    cpp_metrics = None
                print(f">>> [TOOL SUCCESS] Result: {cpp_data.get('result')}")
            else:
                print(f">>> [TOOL ERROR] {cpp_data}")
        except json.JSONDecodeError:
            print(f">>> [TOOL ERROR] Failed to parse C++ output: {tool_output_str}")

    print(f">>> [DEBUG] Tool stage wall time: {tool_wall_ms:.2f} ms")
    return tool_output_str, cpp_metrics, target_path, tool_wall_ms, tool_variant, uprof_wall_ms

# If the file is brand new, write the column headers
if not CSV_FILE.exists():
    with open(CSV_FILE, mode="w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "timestamp",
            "test_name",
            "prompt_length_chars",
            "max_new_tokens",
            "cpu_time_ms",
            "total_cycles",
            "total_instructions",
            "ipc",
            "branch_mispredictions",
            "llc_misses",
        ])

if not INVALID_CSV_FILE.exists():
    with open(INVALID_CSV_FILE, mode="w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "timestamp",
            "test_name",
            "prompt_length_chars",
            "max_new_tokens",
            "cpu_time_ms",
            "total_cycles",
            "total_instructions",
            "ipc",
            "branch_mispredictions",
            "llc_misses",
            "reason",
        ])

if not MULTI_STEP_CSV_FILE.exists():
    with open(MULTI_STEP_CSV_FILE, mode="w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "timestamp",
            "test_name",
            "prompt_length_chars",
            "max_new_tokens",
            "max_tool_steps",
            "tool_steps_executed",
            "cpu_time_ms",
            "python_window_ms",
            "tool_wall_ms",
            "total_cycles",
            "total_instructions",
            "ipc",
            "branch_mispredictions",
            "llc_misses",
            "metrics_valid",
            "tool_parse_fallback_used",
            "tool_sequence",
            "step_trace_json",
        ])

if not PIPELINE_CSV_FILE.exists():
    with open(PIPELINE_CSV_FILE, mode="w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "timestamp",
            "test_name",
            "pipeline_mode",
            "prompt_length_chars",
            "max_new_tokens",
            "max_tool_steps",
            "tool_steps_executed",
            "cpu_time_ms",
            "python_window_ms",
            "tool_wall_ms",
            "total_cycles",
            "total_instructions",
            "ipc",
            "branch_mispredictions",
            "llc_misses",
            "metrics_valid",
            "tool_sequence",
            "step_trace_json",
        ])
app = FastAPI(title="Qwen Local Agentic Profiler", lifespan=lifespan)


@app.get("/health")
def health_check():
    model_loaded = model is not None
    tokenizer_loaded = tokenizer is not None
    uptime_seconds = 0.0
    if SERVER_STARTED_AT is not None:
        uptime_seconds = max(0.0, time.time() - SERVER_STARTED_AT)

    return {
        "status": "ok" if model_loaded and tokenizer_loaded else "initializing",
        "model_loaded": model_loaded,
        "tokenizer_loaded": tokenizer_loaded,
        "model_device": str(model.device) if model_loaded else None,
        "uptime_seconds": round(uptime_seconds, 2),
        "strict_metrics_mode": STRICT_METRICS_MODE,
        "papi_available": PAPI_AVAILABLE,
        "uprof_available": UPROF_PCM_PATH.exists(),
        "uprof_config_available": UPROF_CONFIG_FILE.exists(),
        "timeouts": {
            "uprof_seconds": UPROF_TIMEOUT_SECONDS,
            "tool_seconds": TOOL_TIMEOUT_SECONDS,
        },
        "last_run_status": LAST_RUN.get("status", "unknown"),
        "last_run_timestamp": LAST_RUN.get("timestamp"),
    }


@app.get("/last-run")
def get_last_run():
    return LAST_RUN

# define what the incoming JSON should look like
class GenerateRequest(BaseModel):
    prompt: str
    max_new_tokens: int = 512
    temperature: float = 0.0
    test_name: str = "Unknown"
    max_tool_steps: int = 1
    tool_variants: Optional[Dict[str, str]] = None
    pipeline_mode: str = "llm"
    tool_plan: Optional[List[Dict[str, Any]]] = None
    tool_profile_mode: str = "direct"
    speculative_tools: bool = False
    speculative_min_confidence: float = 0.3


# The schema defining C++ tool for the LLM
AGENT_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "evaluate_math_file",
            "description": "Evaluates a massive, complex mathematical expression stored in a local text file. Use this when the user asks to process the math stress workload.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {
                        "type": "string",
                        "description": "The local path to the text file (e.g., 'workloads/single_step/math_stress_payload.txt')"
                    }
                },
                "required": ["file_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "parse_json_payload",
            "description": "Parses a large JSON payload from disk and summarizes its structure. Use this for JSON parsing stress workloads.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {
                        "type": "string",
                        "description": "The local path to the JSON file (e.g., 'workloads/single_step/json_stress_payload.json')"
                    }
                },
                "required": ["file_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "walk_directory",
            "description": "Recursively crawls a directory tree to count files and calculate total size. Use this for I/O bound directory analysis.",
            "parameters": {
                "type": "object",
                "properties": {
                    "dir_path": {
                        "type": "string",
                        "description": "The local path to the directory (e.g., 'workloads/single_step/mock_fs_payload')"
                    }
                },
                "required": ["dir_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "query_database",
            "description": "Executes a memory-bound full-table scan on a massive SQLite database to count critical errors. Use this when the user asks to query or analyze the database payload.",
            "parameters": {
                "type": "object",
                "properties": {
                    "db_path": {
                        "type": "string",
                        "description": "The local path to the SQLite database file (e.g., 'workloads/single_step/mock_db_payload.db')"
                    }
                },
                "required": ["db_path"]
            }
        }
    }
]

@app.post("/generate")
def generate_text(req: GenerateRequest):
    global LAST_RUN
    if model is None or tokenizer is None:
        raise HTTPException(status_code=503, detail="Model is still loading.")

    try:
        evs = COUNTER_BACKEND.create()
    except PapiNoEventError:
        raise HTTPException(status_code=500, detail="PAPI Event Hardware Mismatch")

    pipeline_mode = req.pipeline_mode.strip().lower()
    if pipeline_mode not in {"llm", "direct"}:
        raise HTTPException(status_code=400, detail="Unsupported pipeline_mode")

    tool_profile_mode = req.tool_profile_mode.strip().lower()
    if tool_profile_mode not in {"direct", "uprof"}:
        raise HTTPException(status_code=400, detail="Unsupported tool_profile_mode")

    speculative_enabled = (
        req.speculative_tools
        and pipeline_mode == "llm"
        and tool_profile_mode == "direct"
        and SpeculativeToolExecutor is not None
    )
    if speculative_enabled and req.tool_variants:
        non_baseline = [
            v for v in req.tool_variants.values()
            if v and v.strip().lower() not in {"baseline"}
        ]
        if non_baseline:
            speculative_enabled = False

    spec_executor = SpeculativeToolExecutor(min_confidence=req.speculative_min_confidence) if speculative_enabled else None

    if pipeline_mode == "direct":
        request_start = time.perf_counter()

        plan: List[Dict[str, Dict[str, str]]] = []
        if req.tool_plan:
            for step in req.tool_plan:
                if not isinstance(step, dict):
                    continue
                tool_name = step.get("name") or step.get("tool")
                args = step.get("args", {})
                if tool_name:
                    plan.append({"name": tool_name, "args": args})

        if not plan:
            plan = build_tool_plan_from_prompt(req.prompt)

        if not plan:
            COUNTER_BACKEND.cleanup(evs)
            raise HTTPException(
                status_code=400,
                detail="Direct pipeline requires tool_plan or tool hints in prompt.",
            )

        max_tool_steps = max(0, req.max_tool_steps)
        if max_tool_steps > 0:
            plan = plan[:max_tool_steps]

        total_cycles = 0
        total_instructions = 0
        total_branch_misses = 0
        total_llc_misses = 0
        total_tool_wall_ms = 0.0
        tool_sequence = []
        step_traces = []
        tool_results = []

        for idx, step in enumerate(plan):
            tool_name = step.get("name", "")
            args = step.get("args", {})
            turn_start = time.perf_counter()

            tool_output_str, cpp_metrics, tool_target, tool_wall_ms, tool_variant, uprof_wall_ms = run_tool(
                tool_name, args, req.tool_variants, tool_profile_mode
            )

            total_tool_wall_ms += tool_wall_ms
            if cpp_metrics:
                total_cycles += cpp_metrics.get("cycles", 0)
                total_instructions += cpp_metrics.get("instructions", 0)
                total_branch_misses += cpp_metrics.get("branch_misses", 0)
                total_llc_misses += cpp_metrics.get("l3_misses", 0)

            tool_label = f"{tool_name}:{tool_variant}" if tool_variant != "baseline" else tool_name
            tool_sequence.append(tool_label)

            result_text = tool_output_str
            try:
                parsed = json.loads(tool_output_str)
                if parsed.get("status") == "success":
                    result_text = parsed.get("result", result_text)
            except json.JSONDecodeError:
                pass

            tool_results.append((tool_label, result_text))
            step_traces.append(
                {
                    "turn": idx + 1,
                    "tool_step": idx + 1,
                    "tool_name": tool_name,
                    "tool_variant": tool_variant,
                    "tool_target": tool_target,
                    "tool_wall_ms": round(tool_wall_ms, 2),
                    "tool_uprof_wall_ms": round(uprof_wall_ms, 2),
                    "tool_profile_mode": tool_profile_mode,
                    "turn_wall_ms": round((time.perf_counter() - turn_start) * 1000, 2),
                    "python_window_ms": 0.0,
                    "gpu_wall_ms": 0.0,
                    "gpu_cuda_event_ms": 0.0,
                    "gpu_launch_overhead_ms": 0.0,
                    "parse_fallback_used": False,
                    "speculative_enabled": False,
                    "speculative_tool_name": None,
                    "speculative_launched": False,
                    "speculative_hit": False,
                    "speculative_used": False,
                    "speculative_predicted_args": None,
                }
            )

        COUNTER_BACKEND.cleanup(evs)

        cpu_time_ms = (time.perf_counter() - request_start) * 1000
        ipc = total_instructions / total_cycles if total_cycles > 0 else 0
        metrics_valid = (
            total_cycles > 0
            and total_instructions > 0
            and (total_branch_misses > 0 or total_llc_misses > 0)
        )

        summary_lines = ["Pipeline results:"]
        for label, result in tool_results:
            summary_lines.append(f"- {label}: {result}")
        response_payload = "\n".join(summary_lines)

        timestamp_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        step_trace_json = json.dumps(step_traces, ensure_ascii=True)
        pipeline_row = [
            timestamp_str,
            req.test_name,
            pipeline_mode,
            len(req.prompt),
            req.max_new_tokens,
            req.max_tool_steps,
            len(plan),
            round(cpu_time_ms, 2),
            0.0,
            round(total_tool_wall_ms, 2),
            total_cycles,
            total_instructions,
            round(ipc, 3),
            total_branch_misses,
            total_llc_misses,
            metrics_valid,
            ";".join(tool_sequence),
            step_trace_json,
        ]

        if not STRICT_METRICS_MODE or metrics_valid or tool_profile_mode == "direct":
            with open(PIPELINE_CSV_FILE, mode="a", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(pipeline_row)

        LAST_RUN = {
            "status": "ok",
            "timestamp": timestamp_str,
            "test_name": req.test_name,
            "pipeline_mode": pipeline_mode,
            "prompt_length_chars": len(req.prompt),
            "max_new_tokens": req.max_new_tokens,
            "max_tool_steps": req.max_tool_steps,
            "tool_steps_executed": len(plan),
            "tool_sequence": tool_sequence,
            "tool_parse_fallback_used": False,
            "request_wall_ms": round(cpu_time_ms, 2),
            "python_window_ms": 0.0,
            "tool_wall_ms": round(total_tool_wall_ms, 2),
            "gpu_wall_ms": 0.0,
            "gpu_cuda_event_ms": 0.0,
            "gpu_launch_overhead_ms": 0.0,
            "tool_profile_mode": tool_profile_mode,
            "metrics_valid": metrics_valid,
            "total_cycles": total_cycles,
            "total_instructions": total_instructions,
            "ipc": round(ipc, 3),
            "branch_mispredictions": total_branch_misses,
            "llc_misses": total_llc_misses,
            "step_trace": step_traces,
            "speculation_enabled": False,
            "speculation_stats": None,
            "csv_logged": (not STRICT_METRICS_MODE) or metrics_valid or tool_profile_mode == "direct",
        }

        return {
            "response": response_payload,
            "metrics_valid": metrics_valid,
        }

    request_start = time.perf_counter()

    messages = [{"role": "user", "content": req.prompt}]
    max_tool_steps = max(0, req.max_tool_steps)
    max_agent_turns = max_tool_steps + 1
    tool_steps_executed = 0
    tool_sequence = []
    step_traces = []

    total_cycles = 0
    total_instructions = 0
    total_branch_misses = 0
    total_llc_misses = 0
    total_python_window_ms = 0.0
    total_tool_wall_ms = 0.0
    total_gpu_wall_ms = 0.0
    total_gpu_cuda_event_ms = 0.0
    total_gpu_launch_overhead_ms = 0.0

    tool_output_str = ""
    last_response_text = ""
    final_response = ""
    parse_fallback_used = False

    for turn_idx in range(max_agent_turns):
        turn_start = time.perf_counter()

        speculative_launched = False
        speculative_tool_name = ""
        if spec_executor is not None:
            speculative_tool_name, _ = infer_tool_from_prompt(req.prompt)
            if speculative_tool_name:
                speculative_launched = spec_executor.speculate(speculative_tool_name, req.prompt)

        # =================================================================
        # [CPU WINDOW 1]: Prompt Assembly & Tokenization
        # =================================================================
        COUNTER_BACKEND.start(evs)
        t0 = time.perf_counter()

        text = tokenizer.apply_chat_template(
            messages,
            tools=AGENT_TOOLS,
            tokenize=False,
            add_generation_prompt=True,
        )

        inputs = tokenizer([text], return_tensors="pt").to(model.device)

        t1 = time.perf_counter()
        pre_results = COUNTER_BACKEND.stop(evs)

        # --- GPU EXECUTION (with CUDA event timing) ---
        gpu_start = time.perf_counter()
        cuda_event_start = torch.cuda.Event(enable_timing=True)
        cuda_event_end = torch.cuda.Event(enable_timing=True)
        cuda_event_start.record()
        with torch.no_grad():
            outputs = model.generate(
                **inputs,
                max_new_tokens=req.max_new_tokens,
                temperature=req.temperature,
                do_sample=False,
            )
        cuda_event_end.record()
        torch.cuda.synchronize()
        gpu_wall_ms = (time.perf_counter() - gpu_start) * 1000
        gpu_cuda_event_ms = cuda_event_start.elapsed_time(cuda_event_end)
        gpu_launch_overhead_ms = gpu_wall_ms - gpu_cuda_event_ms

        # =================================================================
        # [CPU WINDOW 2]: Serialization & Tool Interception
        # =================================================================
        COUNTER_BACKEND.start(evs)
        t2 = time.perf_counter()

        generated_ids = [
            output_ids[len(input_ids):]
            for input_ids, output_ids in zip(inputs.input_ids, outputs)
        ]

        # IMPORTANT: skip_special_tokens=False so we can see Qwen's <tool_call> tags
        response_text = tokenizer.batch_decode(generated_ids, skip_special_tokens=False)[0]
        last_response_text = response_text

        t3 = time.perf_counter()
        post_results = COUNTER_BACKEND.stop(evs)

        # --- Metrics Accumulators ---
        total_cycles += pre_results["cycles"] + post_results["cycles"]
        total_instructions += pre_results["instructions"] + post_results["instructions"]
        total_branch_misses += pre_results["branch_misses"] + post_results["branch_misses"]
        total_llc_misses += pre_results["l3_misses"] + post_results["l3_misses"]

        step_python_window_ms = ((t1 - t0) + (t3 - t2)) * 1000
        total_python_window_ms += step_python_window_ms
        total_gpu_wall_ms += gpu_wall_ms
        total_gpu_cuda_event_ms += gpu_cuda_event_ms
        total_gpu_launch_overhead_ms += gpu_launch_overhead_ms

        tool_candidate = (
            "<tool_call>" in response_text
            or '"name"' in response_text
            or any(alias in response_text for alias in TOOL_NAME_ALIASES)
        )

        if tool_candidate:
            tool_name, args, step_parse_fallback = extract_tool_request(response_text, req.prompt)
            parse_fallback_used = parse_fallback_used or step_parse_fallback
        else:
            tool_name = ""
            args = {}
            step_parse_fallback = False

        if not tool_name:
            final_response = response_text
            break

        if tool_steps_executed >= max_tool_steps:
            final_response = (
                f"Tool steps limit ({max_tool_steps}) reached. Last tool request: {tool_name}.\n"
                f"Last tool output:\n{tool_output_str}"
            )
            break

        print("\n>>> [AGENT TRIGGERED] Tool call detected! Parsing request...")
        speculative_hit = False
        speculative_used = False
        speculative_predicted_args = None

        if spec_executor is not None:
            tool_target = _resolve_tool_target(tool_name, args)
            tool_variant = "baseline"
            uprof_wall_ms = 0.0
            cpp_metrics = None
            tool_stage_wall_ms = 0.0

            def _run_tool_for_spec(t_name: str, t_args: Dict[str, str]) -> str:
                nonlocal tool_output_str, cpp_metrics, tool_target, tool_stage_wall_ms, tool_variant, uprof_wall_ms
                tool_output_str, cpp_metrics, tool_target, tool_stage_wall_ms, tool_variant, uprof_wall_ms = run_tool(
                    t_name, t_args, req.tool_variants, tool_profile_mode
                )
                return tool_output_str

            spec_result = spec_executor.resolve(tool_name, args, run_tool_fn=_run_tool_for_spec)
            speculative_hit = spec_result.was_hit
            speculative_used = spec_result.was_used
            speculative_predicted_args = spec_result.predicted_args

            if spec_result.was_hit:
                tool_output_str = spec_result.output
                tool_stage_wall_ms = spec_result.wall_ms
                tool_target = _resolve_tool_target(tool_name, args)
                tool_variant = "baseline"
                cpp_metrics = None
                uprof_wall_ms = 0.0
        else:
            tool_output_str, cpp_metrics, tool_target, tool_stage_wall_ms, tool_variant, uprof_wall_ms = run_tool(
                tool_name, args, req.tool_variants, tool_profile_mode
            )

        tool_steps_executed += 1
        tool_label = f"{tool_name}:{tool_variant}" if tool_variant != "baseline" else tool_name
        tool_sequence.append(tool_label)
        total_tool_wall_ms += tool_stage_wall_ms

        if cpp_metrics:
            total_cycles += cpp_metrics.get("cycles", 0)
            total_instructions += cpp_metrics.get("instructions", 0)
            total_branch_misses += cpp_metrics.get("branch_misses", 0)
            total_llc_misses += cpp_metrics.get("l3_misses", 0)

        step_traces.append(
            {
                "turn": turn_idx + 1,
                "tool_step": tool_steps_executed,
                "tool_name": tool_name,
                "tool_variant": tool_variant,
                "tool_target": tool_target,
                "tool_wall_ms": round(tool_stage_wall_ms, 2),
                "tool_uprof_wall_ms": round(uprof_wall_ms, 2),
                "tool_profile_mode": tool_profile_mode,
                "turn_wall_ms": round((time.perf_counter() - turn_start) * 1000, 2),
                "python_window_ms": round(step_python_window_ms, 2),
                "gpu_wall_ms": round(gpu_wall_ms, 2),
                "gpu_cuda_event_ms": round(gpu_cuda_event_ms, 2),
                "gpu_launch_overhead_ms": round(gpu_launch_overhead_ms, 2),
                "parse_fallback_used": step_parse_fallback,
                "speculative_enabled": spec_executor is not None,
                "speculative_tool_name": speculative_tool_name,
                "speculative_launched": speculative_launched,
                "speculative_hit": speculative_hit,
                "speculative_used": speculative_used,
                "speculative_predicted_args": speculative_predicted_args,
            }
        )

        if not tool_output_str:
            tool_output_str = json.dumps(
                {
                    "status": "error",
                    "error": "Tool output was empty.",
                }
            )

        messages.append({"role": "assistant", "content": response_text})
        messages.append({"role": "tool", "name": tool_name, "content": tool_output_str})

    COUNTER_BACKEND.cleanup(evs)

    cpu_time_ms = (time.perf_counter() - request_start) * 1000
    ipc = total_instructions / total_cycles if total_cycles > 0 else 0

    print("\n--- COMBINED AGENTIC CPU PROFILE ---")
    print(f"Total Request Wall Time (ms): {cpu_time_ms:.2f}")
    print(f"Python CPU Window Time (ms):  {total_python_window_ms:.2f}")
    print(f"Total IPC:                  {ipc:.3f}")
    print(f"Total Branch Misses:        {total_branch_misses:,}")
    print(f"Total LLC Cache Misses:     {total_llc_misses:,}")
    print(f"Tool Steps Executed:        {tool_steps_executed}")
    print(f"Total Tool Wall Time (ms):  {total_tool_wall_ms:.2f}")
    print("------------------------------------\n")

    timestamp_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    metrics_valid = (
        total_cycles > 0
        and total_instructions > 0
        and (total_branch_misses > 0 or total_llc_misses > 0)
    )

    if req.max_tool_steps > 1:
        step_trace_json = json.dumps(step_traces, ensure_ascii=True)
        tool_sequence_str = ";".join(tool_sequence)
        multistep_row = [
            timestamp_str,
            req.test_name,
            len(req.prompt),
            req.max_new_tokens,
            req.max_tool_steps,
            tool_steps_executed,
            round(cpu_time_ms, 2),
            round(total_python_window_ms, 2),
            round(total_tool_wall_ms, 2),
            total_cycles,
            total_instructions,
            round(ipc, 3),
            total_branch_misses,
            total_llc_misses,
            metrics_valid,
            parse_fallback_used,
            tool_sequence_str,
            step_trace_json,
        ]
        if not STRICT_METRICS_MODE or metrics_valid or tool_profile_mode == "direct":
            with open(MULTI_STEP_CSV_FILE, mode="a", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(multistep_row)
        else:
            print(
                ">>> [METRICS SKIPPED] Multi-step sample not logged because microarchitectural counters are unavailable."
            )
    else:
        row = [
            timestamp_str,
            req.test_name,
            len(req.prompt),
            req.max_new_tokens,
            round(cpu_time_ms, 2),
            total_cycles,
            total_instructions,
            round(ipc, 3),
            total_branch_misses,
            total_llc_misses,
        ]

        if not STRICT_METRICS_MODE or metrics_valid or tool_profile_mode == "direct":
            with open(CSV_FILE, mode="a", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(row)
        else:
            print(
                ">>> [METRICS SKIPPED] Sample not logged because microarchitectural counters are unavailable."
            )

    if final_response:
        response_payload = final_response
    elif tool_output_str:
        response_payload = f"Tool executed successfully.\nRaw output:\n{tool_output_str}"
    else:
        response_payload = last_response_text

    spec_stats = spec_executor.get_stats() if spec_executor is not None else None

    LAST_RUN = {
        "status": "ok",
        "timestamp": timestamp_str,
        "test_name": req.test_name,
        "pipeline_mode": pipeline_mode,
        "prompt_length_chars": len(req.prompt),
        "max_new_tokens": req.max_new_tokens,
        "max_tool_steps": req.max_tool_steps,
        "tool_steps_executed": tool_steps_executed,
        "tool_sequence": tool_sequence,
        "tool_parse_fallback_used": parse_fallback_used,
        "request_wall_ms": round(cpu_time_ms, 2),
        "python_window_ms": round(total_python_window_ms, 2),
        "tool_wall_ms": round(total_tool_wall_ms, 2),
        "gpu_wall_ms": round(total_gpu_wall_ms, 2),
        "gpu_cuda_event_ms": round(total_gpu_cuda_event_ms, 2),
        "gpu_launch_overhead_ms": round(total_gpu_launch_overhead_ms, 2),
        "tool_profile_mode": tool_profile_mode,
        "metrics_valid": metrics_valid,
        "total_cycles": total_cycles,
        "total_instructions": total_instructions,
        "ipc": round(ipc, 3),
        "branch_mispredictions": total_branch_misses,
        "llc_misses": total_llc_misses,
        "step_trace": step_traces,
        "speculation_enabled": spec_executor is not None,
        "speculation_stats": spec_stats,
        "csv_logged": (not STRICT_METRICS_MODE) or metrics_valid or tool_profile_mode == "direct",
    }

    if spec_executor is not None:
        spec_executor.shutdown()

    return {
        "response": response_payload,
        "metrics_valid": metrics_valid,
    }

if __name__ == "__main__":
    uvicorn.run("model_loader:app", host="0.0.0.0", port=2000, reload=False)