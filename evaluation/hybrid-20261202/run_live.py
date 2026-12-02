"""Chạy benchmark hybrid (pilot trên bộ dev hoặc lần chạy chính trên bộ kiểm tra).

Cách dùng: python evaluation/hybrid-20261202/run_live.py
<validate|dry-run|run|judge|analyze> <dev|test>
[--repetitions N] [--variants a,b] [--per-turn-usd ...]

Khóa API lấy từ cấu hình hiện có (Settings); không ghi khóa vào file này.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / "evaluation" / "hybrid-20261202"
OUT = ROOT / "output" / "evaluation-hybrid" / "20261202"
DATABASE_URL = (  # noqa: E501
    "postgresql+psycopg://ecommerce_p1:p1-local-disposable-only@127.0.0.1:55432/ecommerce_p1"
)
MODEL = "gpt-5.4-mini-2026-03-17"
CORPUS_ID = "cor_17992e80bd6be14e465994c571308e9710642342f4aebef4a8db5fc54881"
INDEX_ID = "idx_eba47dd90e51dc1808c23b1a1a6215034c1a8622d22fce2acef3df2d2148"
SPLITS = {
    "dev": (
        HERE / "dev-cases.json",
        "fdaef04c9a64951ad13a09b483537e84afcd9786a9dc47ebcee2993ed6ed8ba0",
    ),
    # Locked by the preregistration (Task B7).
    "test": (
        HERE / "test-cases.json",
        "4a1f623b92d20687688c3af7ba9d82c32a4c1087709d218b0bb540451a341013",
    ),
}


def runtime_env(split: str) -> dict[str, str]:
    return {
        "DATABASE_URL": DATABASE_URL,
        "MODEL_RUNTIME_MODE": "required",
        "OPENAI_MODEL": MODEL,
        "OPENAI_ROUTING_MODEL": MODEL,
        "OPENAI_PLANNING_MODEL": MODEL,
        "OPENAI_SPECIALIST_MODEL": MODEL,
        "OPENAI_SYNTHESIS_MODEL": MODEL,
        "EMBEDDING_BACKEND": "openai",
        "OPENAI_EMBEDDING_MODEL": "text-embedding-3-small",
        "OPENAI_EMBEDDING_DIMENSIONS": "1536",
        "V2_CORPUS_VERSION_ID": CORPUS_ID,
        "V2_INDEX_MANIFEST_ID": INDEX_ID,
        "V2_BUDGET_ACCOUNT_ID": f"hybrid-{split}-account-20261202-r3",
        "OPENAI_CIRCUIT_FAILURE_THRESHOLD": "20",
        "OPENAI_MAX_CONCURRENCY": "1",
    }


def main(argv: list[str]) -> int:
    command, split, *rest = argv
    cases, sha = SPLITS[split]
    os.environ.update(runtime_env(split))
    sys.path.insert(0, str(ROOT))
    os.chdir(ROOT)
    from app.evaluation.hybrid import cli

    return cli.main(
        [
            command,
            "--cases",
            str(cases),
            "--expected-sha256",
            sha,
            "--out",
            str(OUT / split),
            "--database-url",
            DATABASE_URL,
            *rest,
        ]
    )


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
