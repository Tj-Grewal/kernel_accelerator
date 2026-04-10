"""
real_world_tool_profiler.py — Profile real-world LangChain/API tool chains.

Validates the "datacenter primitive" analogy by running actual agentic tools
(web retrieval, vector DB, code sandbox, LangChain/LlamaIndex chains, browser
automation, JSON API round-trip) on the same hardware and collecting the
same PMU signatures as the synthetic kernels.

Usage:
    .\.venv\Scripts\python.exe .\src\real_world_tool_profiler.py
    .\.venv\Scripts\python.exe .\src\real_world_tool_profiler.py --skip-langchain
    .\.venv\Scripts\python.exe .\src\real_world_tool_profiler.py --runs 5
    .\.venv\Scripts\python.exe .\src\real_world_tool_profiler.py --with-uprof

Requirements (install into the project venv):
    pip install langchain langchain-community chromadb requests beautifulsoup4 playwright llama-index
    playwright install chromium
"""

import argparse
import csv
import json
import os
import re
import statistics
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
RESULTS_DIR = ROOT_DIR / "results"
RESULTS_DIR.mkdir(parents=True, exist_ok=True)

REALWORLD_CSV = RESULTS_DIR / "real_world_tool_benchmark.csv"
REALWORLD_HEADERS = [
    "timestamp", "tool_name", "tool_id", "category", "run_id",
    "wall_ms", "result_summary", "error",
]

UPROF_PCM_PATH = Path("C:/Program Files/AMD/AMDuProf/bin/AMDuProfPcm.exe")
UPROF_CONFIG_FILE = ROOT_DIR / "profiling" / "uprof_pmu_windows.xml"
UPROF_CSV = RESULTS_DIR / "real_world_tool_uprof.csv"
UPROF_HEADERS = [
    "timestamp", "tool_name", "tool_id", "category", "run_id",
    "uprof_wall_ms", "cycles", "instructions", "ipc",
    "branch_misses", "l3_misses", "error",
]


def extract_uprof_metric(output: str, metric_name: str) -> float:
    pattern = rf"^{re.escape(metric_name)},([0-9.]+)"
    match = re.search(pattern, output, re.MULTILINE)
    if not match:
        return 0.0
    return float(match.group(1))


# =========================================================================
# Tool 1: HTTP Web Retrieval (requests + BeautifulSoup text extraction)
# =========================================================================
def tool_web_retrieval() -> Tuple[float, str, Optional[str]]:
    """Fetch a real web page and extract text — mirrors agentic web retrieval."""
    try:
        import requests as req_lib
        from bs4 import BeautifulSoup
    except ImportError:
        return 0.0, "", "requests/bs4 not installed"

    url = "https://en.wikipedia.org/wiki/Central_processing_unit"
    t0 = time.perf_counter()
    try:
        resp = req_lib.get(url, timeout=30,
                           headers={"User-Agent": "Mozilla/5.0 AgentBench/1.0"})
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        # Extract all paragraph text — this is what a real RAG pipeline does
        paragraphs = [p.get_text(strip=True) for p in soup.find_all("p")]
        text = "\n".join(paragraphs)
        summary = f"Fetched {len(resp.text)} bytes, extracted {len(paragraphs)} paragraphs ({len(text)} chars)"
    except Exception as e:
        return (time.perf_counter() - t0) * 1000, "", str(e)
    wall_ms = (time.perf_counter() - t0) * 1000
    return wall_ms, summary, None


# =========================================================================
# Tool 2: Vector DB Lookup (chromadb in-memory)
# =========================================================================
def _ensure_chromadb_collection():
    """Create a small in-memory chromadb collection with sample documents."""
    import chromadb

    client = chromadb.Client()
    try:
        collection = client.get_collection("bench_docs")
    except Exception:
        collection = client.create_collection("bench_docs")
        # Insert 500 synthetic documents to simulate a small vector DB
        docs = [f"Server log entry {i}: CPU utilization at {(i * 7) % 100}% "
                f"with {(i * 13) % 50} active threads on core {i % 8}."
                for i in range(500)]
        ids = [f"doc_{i}" for i in range(500)]
        collection.add(documents=docs, ids=ids)
    return collection


def tool_vector_db_lookup() -> Tuple[float, str, Optional[str]]:
    """Query a vector DB — mirrors agentic RAG retrieval."""
    try:
        collection = _ensure_chromadb_collection()
    except ImportError:
        return 0.0, "", "chromadb not installed"
    except Exception as e:
        return 0.0, "", str(e)

    query = "high CPU utilization with many active threads"
    t0 = time.perf_counter()
    try:
        results = collection.query(query_texts=[query], n_results=10)
        n_results = len(results["ids"][0]) if results["ids"] else 0
        summary = f"Vector DB returned {n_results} results for semantic query"
    except Exception as e:
        return (time.perf_counter() - t0) * 1000, "", str(e)
    wall_ms = (time.perf_counter() - t0) * 1000
    return wall_ms, summary, None


# =========================================================================
# Tool 3: Code Execution Sandbox (subprocess Python eval)
# =========================================================================
def tool_code_sandbox() -> Tuple[float, str, Optional[str]]:
    """Execute Python code in a subprocess — mirrors agentic code execution."""
    code = (
        "import math, statistics\n"
        "data = [math.sin(i * 0.01) * math.cos(i * 0.02) for i in range(100000)]\n"
        "result = {'mean': statistics.mean(data), 'stdev': statistics.stdev(data), "
        "'min': min(data), 'max': max(data), 'count': len(data)}\n"
        "print(result)\n"
    )

    python_exe = str(ROOT_DIR / ".venv" / "Scripts" / "python.exe")
    if not os.path.exists(python_exe):
        python_exe = "python"

    t0 = time.perf_counter()
    try:
        result = subprocess.run(
            [python_exe, "-c", code],
            capture_output=True, text=True, timeout=60,
        )
        summary = result.stdout.strip()[:200]
        error = result.stderr.strip()[:200] if result.returncode != 0 else None
    except subprocess.TimeoutExpired:
        return (time.perf_counter() - t0) * 1000, "", "sandbox timeout"
    except Exception as e:
        return (time.perf_counter() - t0) * 1000, "", str(e)
    wall_ms = (time.perf_counter() - t0) * 1000
    return wall_ms, summary, error


# =========================================================================
# Tool 4: JSON API Call (mock REST API round-trip via HTTP to localhost)
# =========================================================================
def tool_json_api_call() -> Tuple[float, str, Optional[str]]:
    """
    Simulate a JSON API tool call — serialize a large JSON payload,
    parse the response.  This measures the JSON serialization/
    deserialization overhead that real agentic API calls incur.
    """
    # Build a large nested JSON payload (simulates tool call arguments)
    payload = {
        "query": "Find all critical server errors in the last 24 hours",
        "filters": {
            "severity": ["CRITICAL", "ERROR"],
            "time_range": {"start": "2026-04-08T00:00:00Z", "end": "2026-04-09T00:00:00Z"},
        },
        "metadata": {f"field_{i}": f"value_{i}" for i in range(200)},
        "nested_data": [
            {"id": i, "message": f"Log entry {i}: " + "x" * 100, "level": "CRITICAL" if i % 50 == 0 else "INFO"}
            for i in range(1000)
        ],
    }

    t0 = time.perf_counter()
    try:
        # Serialize
        json_str = json.dumps(payload, ensure_ascii=True)
        # Deserialize (simulates parsing the API response)
        parsed = json.loads(json_str)
        # Simulate processing — count critical entries
        critical_count = sum(1 for item in parsed["nested_data"] if item["level"] == "CRITICAL")
        summary = f"Serialized {len(json_str)} bytes, parsed back, found {critical_count} critical entries"
    except Exception as e:
        return (time.perf_counter() - t0) * 1000, "", str(e)
    wall_ms = (time.perf_counter() - t0) * 1000
    return wall_ms, summary, None


# =========================================================================
# Tool 5: LangChain Agent Chain (if langchain is installed)
# =========================================================================
def tool_langchain_chain() -> Tuple[float, str, Optional[str]]:
    """
    Run a LangChain tool chain that mimics a real agentic workflow:
    load documents → split text → create embeddings → query.
    This captures the actual CPU overhead of a LangChain pipeline.
    """
    try:
        from langchain.text_splitter import RecursiveCharacterTextSplitter
        from langchain_community.document_loaders import TextLoader
    except ImportError:
        return 0.0, "", "langchain not installed"

    # Create a temporary document to load
    doc_content = "\n".join([
        f"Server log line {i}: Process {i % 100} used {(i * 17) % 100}% CPU "
        f"and {(i * 31) % 64}GB memory on node {i % 16}."
        for i in range(5000)
    ])

    tmp_path = ROOT_DIR / "workloads" / "single_step" / "_langchain_temp.txt"
    tmp_path.write_text(doc_content, encoding="utf-8")

    t0 = time.perf_counter()
    try:
        # Phase 1: Load document
        loader = TextLoader(str(tmp_path), encoding="utf-8")
        docs = loader.load()

        # Phase 2: Split into chunks (typical RAG pipeline)
        splitter = RecursiveCharacterTextSplitter(
            chunk_size=500, chunk_overlap=50
        )
        chunks = splitter.split_documents(docs)

        # Phase 3: Simulate embedding computation (character-level hash)
        # Real embeddings use a model, but this captures the Python overhead
        embeddings = []
        for chunk in chunks:
            text = chunk.page_content
            # Simple hash to simulate compute
            h = sum(ord(c) * (i + 1) for i, c in enumerate(text[:200]))
            embeddings.append(h % 1000000)

        summary = (f"Loaded {len(docs)} docs, split into {len(chunks)} chunks, "
                   f"computed {len(embeddings)} embeddings")
    except Exception as e:
        return (time.perf_counter() - t0) * 1000, "", str(e)
    finally:
        if tmp_path.exists():
            tmp_path.unlink()
    wall_ms = (time.perf_counter() - t0) * 1000
    return wall_ms, summary, None


# =========================================================================
# Tool 6: LlamaIndex Chain (if llama-index is installed)
# =========================================================================
def tool_llamaindex_chain() -> Tuple[float, str, Optional[str]]:
    """
    Run a LlamaIndex pipeline: build an index from documents and query it.
    This mirrors a production RAG workflow with indexing + retrieval.
    """
    try:
        from llama_index.core import Document, Settings, VectorStoreIndex
        try:
            from llama_index.core.embeddings import MockEmbedding
        except Exception:
            MockEmbedding = None
    except ImportError:
        return 0.0, "", "llama-index not installed"

    if MockEmbedding is None:
        return 0.0, "", "llama-index MockEmbedding not available"

    docs = [
        Document(text=f"Log entry {i}: CPU={i % 100}% MEM={(i * 13) % 64}GB")
        for i in range(2000)
    ]

    t0 = time.perf_counter()
    try:
        try:
            Settings.embed_model = MockEmbedding(embedding_dim=384)
        except TypeError:
            Settings.embed_model = MockEmbedding()

        index = VectorStoreIndex.from_documents(docs)
        query_engine = index.as_query_engine(similarity_top_k=5)
        response = query_engine.query("Find log entries with high CPU")
        summary = f"Indexed {len(docs)} docs, response length {len(str(response))}"
    except Exception as e:
        return (time.perf_counter() - t0) * 1000, "", str(e)

    wall_ms = (time.perf_counter() - t0) * 1000
    return wall_ms, summary, None


# =========================================================================
# Tool 7: Playwright Browser Automation (if playwright is installed)
# =========================================================================
def tool_playwright_browser() -> Tuple[float, str, Optional[str]]:
    """
    Use Playwright to load a real web page, extract title and body text.
    Mirrors browser-automation overhead in agentic tools.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return 0.0, "", "playwright not installed"

    url = "https://example.com"
    t0 = time.perf_counter()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(url, timeout=30_000)
            title = page.title()
            body_text = page.inner_text("body")
            browser.close()
        summary = f"Loaded {url} title='{title}' body_chars={len(body_text)}"
    except Exception as e:
        return (time.perf_counter() - t0) * 1000, "", str(e)

    wall_ms = (time.perf_counter() - t0) * 1000
    return wall_ms, summary, None


# =========================================================================
# Tool 8: File System Metadata Extraction (production-like)
# =========================================================================
def tool_fs_metadata_extraction() -> Tuple[float, str, Optional[str]]:
    """
    Walk a directory tree and extract metadata (size, mtime, extension stats).
    This is what real agentic file-analysis tools do — more complex than
    a simple recursive_directory_iterator count.
    """
    import os
    target_dir = str(ROOT_DIR)  # Walk the entire project directory

    t0 = time.perf_counter()
    try:
        ext_stats: Dict[str, int] = {}
        total_files = 0
        total_bytes = 0
        largest_file = ("", 0)

        for dirpath, dirnames, filenames in os.walk(target_dir):
            # Skip .git and .venv
            dirnames[:] = [d for d in dirnames if d not in (".git", ".venv", "__pycache__", "node_modules")]
            for fname in filenames:
                fpath = os.path.join(dirpath, fname)
                try:
                    stat = os.stat(fpath)
                    size = stat.st_size
                    total_files += 1
                    total_bytes += size
                    ext = os.path.splitext(fname)[1].lower() or "(no ext)"
                    ext_stats[ext] = ext_stats.get(ext, 0) + 1
                    if size > largest_file[1]:
                        largest_file = (fname, size)
                except OSError:
                    pass

        top_exts = sorted(ext_stats.items(), key=lambda x: -x[1])[:5]
        summary = (f"Scanned {total_files} files ({total_bytes:,} bytes), "
                   f"top exts: {top_exts}, largest: {largest_file[0]} ({largest_file[1]:,} bytes)")
    except Exception as e:
        return (time.perf_counter() - t0) * 1000, "", str(e)
    wall_ms = (time.perf_counter() - t0) * 1000
    return wall_ms, summary, None


# =========================================================================
# Benchmark Runner
# =========================================================================
TOOL_REGISTRY = [
    {"id": "web_retrieval", "name": "Web Retrieval (HTTP+BS4)", "fn": tool_web_retrieval, "category": "io"},
    {"id": "vector_db", "name": "Vector DB Lookup (ChromaDB)", "fn": tool_vector_db_lookup, "category": "mixed"},
    {"id": "code_sandbox", "name": "Code Sandbox (subprocess)", "fn": tool_code_sandbox, "category": "compute"},
    {"id": "json_api", "name": "JSON API Roundtrip", "fn": tool_json_api_call, "category": "mixed"},
    {"id": "langchain", "name": "LangChain Document Chain", "fn": tool_langchain_chain, "category": "mixed"},
    {"id": "llamaindex", "name": "LlamaIndex Chain", "fn": tool_llamaindex_chain, "category": "mixed"},
    {"id": "playwright", "name": "Playwright Browser Automation", "fn": tool_playwright_browser, "category": "io"},
    {"id": "fs_metadata", "name": "FS Metadata Extraction", "fn": tool_fs_metadata_extraction, "category": "io"},
]

TOOL_BY_ID = {tool["id"]: tool for tool in TOOL_REGISTRY}


def init_csv(path: Path, headers: List[str], fresh: bool) -> None:
    if fresh or not path.exists():
        with open(path, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(headers)


def log_row(path: Path, row: list) -> None:
    with open(path, "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow(row)


def run_tool_by_id(tool_id: str) -> Tuple[float, str, Optional[str]]:
    tool = TOOL_BY_ID.get(tool_id)
    if not tool:
        return 0.0, "", f"unknown tool_id: {tool_id}"
    return tool["fn"]()


def emit_tool_json(tool_id: str) -> None:
    wall_ms, summary, error = run_tool_by_id(tool_id)
    payload = {
        "status": "success" if not error else "error",
        "tool_id": tool_id,
        "wall_ms": round(wall_ms, 3),
        "summary": summary,
        "error": error or "",
    }
    print(json.dumps(payload, ensure_ascii=True))


def extract_child_json(output: str) -> Optional[dict]:
    for line in output.splitlines():
        stripped = line.strip()
        if stripped.startswith("{") and "\"tool_id\"" in stripped:
            try:
                return json.loads(stripped)
            except json.JSONDecodeError:
                continue
    return None


def run_with_uprof(tool_id: str) -> Tuple[float, Dict[str, float], str, Optional[str]]:
    """Run a child tool under uProf and return (wall_ms, metrics, summary, error)."""
    python_exe = sys.executable or "python"
    script_path = str(Path(__file__).resolve())

    cmd = [
        str(UPROF_PCM_PATH),
        "-r",
        "-i", str(UPROF_CONFIG_FILE.resolve()),
        "-C",
        "-d", "5",
        "-c", "core=0",
        "--",
        python_exe,
        script_path,
        "--run-tool",
        tool_id,
    ]

    t0 = time.perf_counter()
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False,
            timeout=300,
        )
    except subprocess.TimeoutExpired:
        return 0.0, {}, "", "uprof timeout"

    wall_ms = (time.perf_counter() - t0) * 1000
    combined = (result.stdout or "") + "\n" + (result.stderr or "")

    metrics = {
        "cycles": extract_uprof_metric(combined, "CPU Cycles"),
        "instructions": extract_uprof_metric(combined, "Retired Instructions"),
        "branch_misses": extract_uprof_metric(combined, "Branch Mispredictions"),
        "l3_misses": extract_uprof_metric(combined, "L3 Miss"),
    }
    ipc = metrics["instructions"] / metrics["cycles"] if metrics["cycles"] > 0 else 0.0
    metrics["ipc"] = round(ipc, 4)

    child_json = extract_child_json(combined)
    summary = child_json.get("summary", "") if child_json else ""
    error = None
    if not child_json:
        error = "child output not found"
    elif child_json.get("error"):
        error = child_json.get("error")
    elif not any(v > 0 for v in [metrics["cycles"], metrics["instructions"]]):
        error = "no PMU data returned"

    return wall_ms, metrics, summary, error


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Profile real-world agentic tool chains"
    )
    parser.add_argument("--runs", type=int, default=10,
                        help="Timing runs per tool")
    parser.add_argument("--warmup", type=int, default=2,
                        help="Warmup runs (not logged)")
    parser.add_argument("--fresh", action="store_true",
                        help="Overwrite previous CSVs")
    parser.add_argument("--with-uprof", action="store_true",
                        help="Collect AMDuProf PMU data for each tool")
    parser.add_argument("--uprof-runs", type=int, default=5,
                        help="AMDuProf runs per tool")
    parser.add_argument("--uprof-warmup", type=int, default=1,
                        help="Warmup runs for AMDuProf mode")
    parser.add_argument("--run-tool", type=str, default=None,
                        help="Run a single tool and emit JSON (internal)")
    parser.add_argument("--skip-langchain", action="store_true",
                        help="Skip LangChain tool (if not installed)")
    parser.add_argument("--skip-llamaindex", action="store_true",
                        help="Skip LlamaIndex tool (if not installed)")
    parser.add_argument("--skip-playwright", action="store_true",
                        help="Skip Playwright tool (if not installed)")
    parser.add_argument("--skip-web", action="store_true",
                        help="Skip web retrieval (requires internet)")
    parser.add_argument("--skip-chromadb", action="store_true",
                        help="Skip ChromaDB tool (if not installed)")
    args = parser.parse_args()

    if args.run_tool:
        emit_tool_json(args.run_tool)
        return

    init_csv(REALWORLD_CSV, REALWORLD_HEADERS, args.fresh)
    if args.with_uprof:
        init_csv(UPROF_CSV, UPROF_HEADERS, args.fresh)

    has_uprof = UPROF_PCM_PATH.exists() and UPROF_CONFIG_FILE.exists()
    if args.with_uprof and not has_uprof:
        print("[WARN] AMDuProf not found; skipping PMU runs.")

    skip_set = set()
    if args.skip_langchain:
        skip_set.add("langchain")
    if args.skip_llamaindex:
        skip_set.add("llamaindex")
    if args.skip_playwright:
        skip_set.add("playwright")
    if args.skip_web:
        skip_set.add("web_retrieval")
    if args.skip_chromadb:
        skip_set.add("vector_db")

    print(f"\n{'='*60}")
    print(f"Real-World Tool Profiler ({args.runs} runs per tool)")
    print(f"{'='*60}\n")

    summary_data: Dict[str, Dict[str, Any]] = {}

    for tool_cfg in TOOL_REGISTRY:
        tool_id = tool_cfg["id"]
        name = tool_cfg["name"]
        if tool_id in skip_set:
            print(f"  [SKIP] {name}")
            continue

        fn = tool_cfg["fn"]
        cat = tool_cfg["category"]
        print(f"  {name}:", end=" ", flush=True)

        walls = []

        # Warmup
        for _ in range(args.warmup):
            fn()

        for run_id in range(1, args.runs + 1):
            wall_ms, summary, error = fn()
            ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            log_row(REALWORLD_CSV, [
                ts, name, tool_id, cat, run_id,
                round(wall_ms, 3), summary[:200] if summary else "",
                error or "",
            ])
            if error:
                print("E", end="", flush=True)
            else:
                walls.append(wall_ms)
                print(".", end="", flush=True)

        if walls:
            mean = statistics.mean(walls)
            stdev = statistics.pstdev(walls) if len(walls) > 1 else 0.0
            print(f" mean={mean:.1f}ms stdev={stdev:.1f}ms (N={len(walls)})")
            summary_data[name] = {"category": cat, "mean": mean, "stdev": stdev, "n": len(walls)}
        else:
            print(" (no successful runs)")

        if args.with_uprof and has_uprof:
            print(f"    PMU:", end=" ", flush=True)
            for _ in range(max(0, args.uprof_warmup)):
                run_with_uprof(tool_id)

            for run_id in range(1, args.uprof_runs + 1):
                wall_ms, metrics, summary, error = run_with_uprof(tool_id)
                ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                log_row(UPROF_CSV, [
                    ts, name, tool_id, cat, run_id,
                    round(wall_ms, 2),
                    int(metrics.get("cycles", 0)),
                    int(metrics.get("instructions", 0)),
                    round(metrics.get("ipc", 0), 4),
                    int(metrics.get("branch_misses", 0)),
                    int(metrics.get("l3_misses", 0)),
                    error or "",
                ])
                print("E" if error else ".", end="", flush=True)
            print("")

    # Print comparison table
    print(f"\n{'='*60}")
    print("COMPARISON: Real-World vs Synthetic Tool Latencies")
    print(f"{'='*60}")
    print(f"{'Tool':<35} {'Category':<10} {'Mean (ms)':>10} {'StDev':>10}")
    print("-" * 65)
    for name, data in summary_data.items():
        print(f"{name:<35} {data['category']:<10} {data['mean']:>10.1f} {data['stdev']:>10.1f}")
    print(f"\nResults saved to: {REALWORLD_CSV}")
    if args.with_uprof and has_uprof:
        print(f"PMU results saved to: {UPROF_CSV}")


if __name__ == "__main__":
    main()
