"""Chạy bổ sung biến thể Lai tắt RAG (hybrid_no_rag) trên bộ kiểm tra Đợt 4.

Lần chạy này thêm sau lần chạy chính, không nằm trong khai báo trước. Dùng
cùng bộ câu hỏi, mô hình, kho dữ liệu và judge như run_live.py, nhưng ghi vào
thư mục kết quả và tài khoản ngân sách riêng để không đụng dữ liệu đã chốt.

Cách dùng: python evaluation/hybrid-20261202/run_no_rag.py
<validate|dry-run|run|judge> [--budget-usd N]
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import run_live  # noqa: E402

OUT = run_live.OUT / "test-no-rag"
_base_env = run_live.runtime_env


def _env(split: str) -> dict[str, str]:
    env = _base_env(split)
    env["V2_BUDGET_ACCOUNT_ID"] = "hybrid-test-no-rag-account-20261203"
    return env


def main(argv: list[str]) -> int:
    command, *rest = argv
    run_live.runtime_env = _env
    return run_live.main(
        [
            command,
            "test",
            "--variants",
            "hybrid_no_rag",
            "--per-turn-usd",
            "hybrid_no_rag=0.0045",
            *rest,
            "--out",
            str(OUT),
        ]
    )


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
