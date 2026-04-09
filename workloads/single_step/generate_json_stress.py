import argparse
import json
import random
import string
from pathlib import Path


def random_word(length: int) -> str:
    return "".join(random.choices(string.ascii_letters + string.digits, k=length))


def build_record(idx: int) -> dict:
    return {
        "id": idx,
        "timestamp": f"2026-04-05T12:{idx % 60:02d}:{(idx * 7) % 60:02d}Z",
        "severity": random.choice(["INFO", "WARN", "ERROR", "DEBUG"]),
        "message": random_word(48),
        "tags": [random_word(6), random_word(6), random_word(6)],
        "metrics": {
            "latency_ms": round(random.random() * 500, 3),
            "cpu": round(random.random() * 100, 2),
            "mem": round(random.random() * 64, 2),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a large JSON payload for parser stress tests.")
    parser.add_argument("--rows", type=int, default=20000, help="Number of records to generate")
    parser.add_argument("--output", default="workloads/single_step/json_stress_payload.json")
    args = parser.parse_args()

    payload = {
        "source": "tool-kernel-suite",
        "version": "1.0",
        "records": [build_record(i) for i in range(args.rows)],
    }

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, separators=(",", ":"))

    size_mb = output_path.stat().st_size / (1024 * 1024)
    print(f"Wrote {output_path} ({size_mb:.2f} MB)")


if __name__ == "__main__":
    main()
