"""
speculative_tool_preexec.py — Speculative Tool Pre-Execution Engine.

Novel optimization: begin tool execution in parallel with the GPU's next
token generation, using a prefix-match heuristic on the partially-decoded
tool-call JSON.  When the LLM starts emitting a tool_call token sequence
(e.g., `<tool_call>{"name": "query_database"`), we can speculatively
launch the tool binary before the full arguments JSON is complete.

The speculative pipeline works in three stages:
  1. DETECT:  Monitor the token stream for `<tool_call>` prefix.
  2. PREDICT: Once the tool name is visible, predict likely arguments
              from the prompt context and tool schema.
  3. EXECUTE: Launch the tool with predicted arguments on a background
              thread.  If prediction matches final arguments, the result
              is already available (latency hiding).  If not, discard
              and re-run with correct arguments.

This module can be imported by model_loader.py to enable speculative
mode via `--speculative-tools`.

Usage:
    # Standalone test
    python src/speculative_tool_preexec.py

    # Integrate with model_loader.py by importing SpeculativeToolExecutor
"""

import hashlib
import json
import os
import re
import subprocess
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent


@dataclass
class ToolPrediction:
    """A predicted tool invocation based on partial token stream."""
    tool_name: str
    predicted_args: Dict[str, Any]
    confidence: float  # 0.0 to 1.0
    prediction_source: str  # "prompt_match", "schema_default", "history"


@dataclass
class SpeculativeResult:
    """Result of a speculative tool execution."""
    tool_name: str
    predicted_args: Dict[str, Any]
    actual_args: Optional[Dict[str, Any]]
    output: str
    wall_ms: float
    was_hit: bool  # Did predicted args match actual args?
    was_used: bool  # Was the speculative result actually used?


@dataclass
class SpeculativeStats:
    """Track speculation accuracy across a session."""
    total_predictions: int = 0
    hits: int = 0
    misses: int = 0
    wasted_ms: float = 0.0
    saved_ms: float = 0.0


class ToolArgumentPredictor:
    """
    Predicts tool arguments from prompt context and tool schemas.

    The predictor uses a combination of:
    1. Prompt regex matching — extract file paths, DB paths, and directory
       paths mentioned in the user prompt.
    2. Schema defaults — use default arguments from tool definitions.
    3. Historical patterns — track which arguments were used for each tool
       in recent calls and predict the same.
    """

    # Regex patterns to extract likely arguments from prompts
    PATH_PATTERNS = [
        # Match quoted file paths
        r"""['"]([^'"]*\.(txt|json|db|csv|py|cpp|log))['"]\s*""",
        # Match workload paths
        r"""(workloads/[^\s'"]+)""",
        # Match directory paths
        r"""(?:directory|folder|dir|path)\s+(?:at\s+)?['"]?([^\s'"]+)['"]?""",
    ]

    # Default argument templates per tool
    TOOL_DEFAULTS = {
        "evaluate_math_file": {
            "file_path": "workloads/single_step/math_stress_payload.txt"
        },
        "parse_json_payload": {
            "file_path": "workloads/single_step/json_stress_payload.json"
        },
        "query_database": {
            "db_path": "workloads/single_step/mock_db_payload.db"
        },
        "walk_directory": {
            "dir_path": "workloads/single_step/mock_fs_payload"
        },
    }

    def __init__(self):
        self.history: Dict[str, List[Dict[str, Any]]] = {}

    def predict(self, tool_name: str, prompt: str) -> ToolPrediction:
        """Predict arguments for a tool call based on available context."""

        # Strategy 1: Prompt regex matching (highest confidence)
        prompt_args = self._extract_from_prompt(tool_name, prompt)
        if prompt_args:
            return ToolPrediction(
                tool_name=tool_name,
                predicted_args=prompt_args,
                confidence=0.85,
                prediction_source="prompt_match",
            )

        # Strategy 2: Historical patterns
        if tool_name in self.history and self.history[tool_name]:
            last_args = self.history[tool_name][-1]
            return ToolPrediction(
                tool_name=tool_name,
                predicted_args=last_args,
                confidence=0.60,
                prediction_source="history",
            )

        # Strategy 3: Schema defaults (lowest confidence)
        if tool_name in self.TOOL_DEFAULTS:
            return ToolPrediction(
                tool_name=tool_name,
                predicted_args=dict(self.TOOL_DEFAULTS[tool_name]),
                confidence=0.40,
                prediction_source="schema_default",
            )

        return ToolPrediction(
            tool_name=tool_name,
            predicted_args={},
            confidence=0.0,
            prediction_source="none",
        )

    def record_actual(self, tool_name: str, actual_args: Dict[str, Any]) -> None:
        """Record actual arguments to improve future predictions."""
        if tool_name not in self.history:
            self.history[tool_name] = []
        self.history[tool_name].append(actual_args)
        # Keep only last 10 entries per tool
        if len(self.history[tool_name]) > 10:
            self.history[tool_name] = self.history[tool_name][-10:]

    def _extract_from_prompt(self, tool_name: str, prompt: str) -> Optional[Dict[str, Any]]:
        """Extract likely arguments by regex-matching the user prompt."""
        for pattern in self.PATH_PATTERNS:
            matches = re.findall(pattern, prompt, re.IGNORECASE)
            if not matches:
                continue

            for match in matches:
                path = match[0] if isinstance(match, tuple) else match

                if tool_name == "evaluate_math_file" and path.endswith(".txt"):
                    return {"file_path": path}
                elif tool_name == "parse_json_payload" and path.endswith(".json"):
                    return {"file_path": path}
                elif tool_name == "query_database" and path.endswith(".db"):
                    return {"db_path": path}
                elif tool_name == "walk_directory" and os.path.isdir(
                    str(ROOT_DIR / path)
                ):
                    return {"dir_path": path}

        return None


def _args_match(predicted: Dict[str, Any], actual: Dict[str, Any]) -> bool:
    """Check if predicted arguments match actual arguments."""
    if set(predicted.keys()) != set(actual.keys()):
        return False
    for key in predicted:
        # Normalize paths for comparison
        pred_val = str(predicted[key]).replace("\\", "/").rstrip("/")
        act_val = str(actual[key]).replace("\\", "/").rstrip("/")
        if pred_val != act_val:
            return False
    return True


class SpeculativeToolExecutor:
    """
    Manages speculative tool execution in parallel with GPU inference.

    Usage:
        executor = SpeculativeToolExecutor()

        # When <tool_call> prefix detected in partial token stream:
        executor.speculate(tool_name="query_database", prompt=user_prompt)

        # When full tool call is parsed:
        result = executor.resolve(
            tool_name="query_database",
            actual_args={"db_path": "workloads/single_step/mock_db_payload.db"},
            run_tool_fn=run_tool_callable,
        )
        # result is either the speculative output (cache hit) or freshly run

        stats = executor.get_stats()
    """

    # Map of tool names to binary paths (mirrors model_loader.py)
    TOOL_BINARY_MAP = {
        "evaluate_math_file": "tools/calculator/eval_baseline.exe",
        "parse_json_payload": "tools/json_parser/json_parse_baseline.exe",
        "query_database": "tools/db_retrieval/db_lookup_baseline.exe",
        "walk_directory": "tools/io_walker/io_walker_baseline.exe",
    }

    TOOL_ARG_KEY_MAP = {
        "evaluate_math_file": "file_path",
        "parse_json_payload": "file_path",
        "query_database": "db_path",
        "walk_directory": "dir_path",
    }

    def __init__(self, min_confidence: float = 0.3, max_workers: int = 2):
        self.predictor = ToolArgumentPredictor()
        self.min_confidence = min_confidence
        self.stats = SpeculativeStats()
        self.executor = ThreadPoolExecutor(max_workers=max_workers)

        # Currently in-flight speculative executions
        self._pending: Dict[str, Tuple[Future, ToolPrediction, float]] = {}
        self._lock = threading.Lock()

    def speculate(self, tool_name: str, prompt: str) -> bool:
        """
        Start speculative execution for a tool.  Call this as soon as
        the tool name is detected in the partial token stream.

        Returns True if speculation was launched, False if confidence
        was too low or the tool is unknown.
        """
        if tool_name not in self.TOOL_BINARY_MAP:
            return False

        with self._lock:
            if tool_name in self._pending:
                return False

        prediction = self.predictor.predict(tool_name, prompt)
        if prediction.confidence < self.min_confidence:
            return False

        # Launch speculative execution
        t_start = time.perf_counter()

        def _run_spec():
            binary_rel = self.TOOL_BINARY_MAP[tool_name]
            binary_path = str((ROOT_DIR / binary_rel).resolve())
            arg_key = self.TOOL_ARG_KEY_MAP.get(tool_name, "file_path")
            workload = prediction.predicted_args.get(arg_key, "")
            workload_path = str((ROOT_DIR / workload).resolve()) if workload else ""

            if not os.path.exists(binary_path):
                return "", 0.0

            t0 = time.perf_counter()
            try:
                result = subprocess.run(
                    [binary_path, workload_path],
                    capture_output=True, text=True,
                    timeout=120,
                )
                output = result.stdout.strip()
            except Exception:
                output = ""
            wall_ms = (time.perf_counter() - t0) * 1000
            return output, wall_ms

        future = self.executor.submit(_run_spec)

        with self._lock:
            self._pending[tool_name] = (future, prediction, t_start)
            self.stats.total_predictions += 1

        return True

    def resolve(
        self,
        tool_name: str,
        actual_args: Dict[str, Any],
        run_tool_fn=None,
    ) -> SpeculativeResult:
        """
        Resolve a speculative execution.  If the predicted args match
        the actual args, return the cached result (HIT).  Otherwise,
        discard the speculative result and run with actual args (MISS).
        """
        self.predictor.record_actual(tool_name, actual_args)

        with self._lock:
            pending = self._pending.pop(tool_name, None)

        if pending is None:
            # No speculation was launched — run normally
            if run_tool_fn:
                t0 = time.perf_counter()
                output = run_tool_fn(tool_name, actual_args)
                wall_ms = (time.perf_counter() - t0) * 1000
            else:
                output, wall_ms = "", 0.0

            return SpeculativeResult(
                tool_name=tool_name,
                predicted_args={},
                actual_args=actual_args,
                output=output,
                wall_ms=wall_ms,
                was_hit=False,
                was_used=False,
            )

        future, prediction, spec_start = pending
        spec_output, spec_wall_ms = future.result(timeout=120)

        is_hit = _args_match(prediction.predicted_args, actual_args)

        if is_hit:
            # CACHE HIT — use speculative result
            self.stats.hits += 1
            self.stats.saved_ms += spec_wall_ms
            return SpeculativeResult(
                tool_name=tool_name,
                predicted_args=prediction.predicted_args,
                actual_args=actual_args,
                output=spec_output,
                wall_ms=spec_wall_ms,
                was_hit=True,
                was_used=True,
            )
        else:
            # CACHE MISS — discard and re-run
            self.stats.misses += 1
            self.stats.wasted_ms += spec_wall_ms

            if run_tool_fn:
                t0 = time.perf_counter()
                output = run_tool_fn(tool_name, actual_args)
                wall_ms = (time.perf_counter() - t0) * 1000
            else:
                output, wall_ms = "", 0.0

            return SpeculativeResult(
                tool_name=tool_name,
                predicted_args=prediction.predicted_args,
                actual_args=actual_args,
                output=output,
                wall_ms=wall_ms,
                was_hit=False,
                was_used=False,
            )

    def get_stats(self) -> Dict[str, Any]:
        """Return speculation statistics."""
        total = self.stats.total_predictions
        hit_rate = self.stats.hits / total if total > 0 else 0.0
        return {
            "total_predictions": total,
            "hits": self.stats.hits,
            "misses": self.stats.misses,
            "hit_rate": round(hit_rate, 3),
            "saved_ms": round(self.stats.saved_ms, 2),
            "wasted_ms": round(self.stats.wasted_ms, 2),
            "net_benefit_ms": round(self.stats.saved_ms - self.stats.wasted_ms, 2),
        }

    def shutdown(self):
        """Shutdown the thread pool."""
        self.executor.shutdown(wait=False)


class PartialTokenStreamDetector:
    """
    Detects tool call prefixes in a streaming token sequence.
    As tokens arrive one-by-one from the LLM, this class maintains
    a buffer and checks for tool_call patterns.

    Usage in a streaming inference loop:
        detector = PartialTokenStreamDetector()
        for token in token_stream:
            detector.feed(token)
            if detector.detected_tool_name:
                # Launch speculative execution!
                speculative_executor.speculate(
                    detector.detected_tool_name, user_prompt
                )
    """

    TOOL_CALL_PATTERN = re.compile(
        r'<tool_call>\s*\{\s*"name"\s*:\s*"([^"]+)"'
    )

    # Quick prefix match for early detection
    TOOL_CALL_PREFIX = "<tool_call>"

    def __init__(self):
        self.buffer = ""
        self.detected_tool_name: Optional[str] = None
        self._detection_complete = False

    def feed(self, token: str) -> Optional[str]:
        """
        Feed the next token.  Returns the tool name if a tool call
        is detected, otherwise None.  Once detected, subsequent
        calls return None (detection is one-shot per instance).
        """
        if self._detection_complete:
            return None

        self.buffer += token

        # Check if we have enough of the prefix
        if self.TOOL_CALL_PREFIX not in self.buffer:
            # Trim buffer to avoid unbounded growth — keep last 200 chars
            if len(self.buffer) > 200:
                self.buffer = self.buffer[-200:]
            return None

        # Try to extract tool name
        match = self.TOOL_CALL_PATTERN.search(self.buffer)
        if match:
            self.detected_tool_name = match.group(1)
            self._detection_complete = True
            return self.detected_tool_name

        return None

    def reset(self):
        """Reset for the next turn's token stream."""
        self.buffer = ""
        self.detected_tool_name = None
        self._detection_complete = False


# =========================================================================
# Standalone test / demo
# =========================================================================
def _demo():
    """Demonstrate speculative tool pre-execution."""
    print("\n" + "=" * 60)
    print("Speculative Tool Pre-Execution Demo")
    print("=" * 60)

    executor = SpeculativeToolExecutor(min_confidence=0.3)
    prompt = (
        "I need to analyze our server logs. Please query the database "
        "at 'workloads/single_step/mock_db_payload.db' and then parse "
        "the JSON at 'workloads/single_step/json_stress_payload.json'."
    )

    # Simulate token stream detection
    detector = PartialTokenStreamDetector()
    fake_tokens = [
        "I'll ", "help ", "you ", "with ", "that.\n",
        "<tool_call>", '{"', 'name": "', "query_database", '", ',
        '"arguments": {', '"db_path": "',
        "workloads/single_step/mock_db_payload.db", '"}}',
        "</tool_call>"
    ]

    print("\n1. Simulating token stream...")
    for token in fake_tokens:
        result = detector.feed(token)
        if result:
            print(f"   Tool detected in partial stream: {result}")
            launched = executor.speculate(result, prompt)
            print(f"   Speculative execution launched: {launched}")
            break

    # Simulate GPU inference continuing for ~500ms
    print("\n2. GPU inference continues for 500ms...")
    time.sleep(0.5)

    # Now the full argument JSON is available
    actual_args = {"db_path": "workloads/single_step/mock_db_payload.db"}
    print(f"\n3. Full arguments parsed: {actual_args}")

    result = executor.resolve("query_database", actual_args)
    print(f"\n4. Resolution:")
    print(f"   Hit: {result.was_hit} | Wall: {result.wall_ms:.1f}ms")
    print(f"   Output preview: {result.output[:100]}..." if result.output else "   (no output)")

    stats = executor.get_stats()
    print(f"\n5. Session stats: {json.dumps(stats, indent=2)}")

    executor.shutdown()


if __name__ == "__main__":
    _demo()
