"""Chạy benchmark hybrid vòng 5 (hiểu câu hỏi + bộ định tuyến rules-v2 + books-v3).

Hai bộ câu hỏi:
- ``heldout``: bộ mới soạn ngày 2026-12-03, chưa từng dùng để chỉnh hệ thống.
- ``heldout-after-fix``: cùng bộ held-out, chạy lại sau khi sửa hai lỗi tìm
  thấy nhờ đọc lần chạy held-out đầu tiên (không còn là held-out sạch).
- ``heldout2``: bộ held-out thứ hai, soạn mù sau ba bản sửa hiểu câu hỏi.
- ``heldout3``: bộ held-out thứ ba, soạn mù sau rules-v3 và bản sửa câu hỏi nối tiếp.
- ``heldout4``: bộ held-out thứ tư, soạn mù sau bản sửa hiểu câu hỏi tự nhiên (ad99bdd).
- ``heldout4-after-fix``: cùng bộ thứ tư, chạy lại sau các sửa lỗi chọn từ lỗi của chính bộ này (không sạch).
- ``heldout3-after-fix``: bộ thứ ba chạy lại sau a0106f2 (sửa chọn từ lỗi bộ thứ tư; bộ thứ ba đã được đọc cho ad99bdd).
- ``heldout5``: bộ held-out thứ năm, soạn mù sau a0106f2 và 1e183e7, hỏi trên kho books-v4.
- ``heldout8``: bộ held-out thứ tám, soạn mù sau rules-v4, hỏi trên kho books-v5.
- ``test-rerun``: bộ kiểm tra cũ của 2026-12-02, chạy lại để so trước/sau trên
  cùng câu hỏi (bộ này đã được xem khi sửa lỗi nên không còn là held-out).

Cách dùng: python evaluation/hybrid-20261203/run_live.py
<validate|dry-run|run|judge|calibrate|analyze> <heldout|test-rerun>
[--repetitions N] [--variants a,b] [--budget-usd X]

Khóa API và địa chỉ cơ sở dữ liệu lấy từ cấu hình hiện có (biến môi trường
hoặc file .env qua Settings); không ghi chúng vào file này.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / "evaluation" / "hybrid-20261203"
OUT = ROOT / "output" / "evaluation-hybrid" / "20261203"
MODEL = "gpt-5.4-mini-2026-03-17"
# books-v3 corpus (104/200 titles) published on 2026-12-03.
CORPUS_ID = "cor_d435648f35741ce8c3d092761e2b1f5b9ecacd79176f9d6bfdcc9b144d51"
INDEX_ID = "idx_4ce18306bae7890df121acf35b104abcd5d67208bf3d51997e90dd9ddbbf"
# books-v4 corpus (170/200 titles) published on 2026-12-04.
CORPUS_V4 = (
    "cor_213413af248260df767b1e1dd5d993b668c1155c47702f253a6cc9a76cf9",
    "idx_d33e113a319731aeb7f585e7cd8e8f61da0325f8736227a21338e3cf48d4",
)
# books-v5 corpus (same 170/200 titles, fuller notes) published on 2026-12-08.
CORPUS_V5 = (
    "cor_0d6288ba55d3ba8d972de158ac01d35803d5c03cca9f9f426afdfcd2ebe5",
    "idx_80fce3d9da6d288868d8f0ed7c9b9e9bf74cd5b140873fd5061f4d248128",
)
SPLIT_CORPUS = {"heldout8": CORPUS_V5, "heldout8-r2": CORPUS_V5, "heldout8-r3": CORPUS_V5, "heldout5": CORPUS_V4, "heldout6": CORPUS_V4, "heldout7": CORPUS_V4, "heldout6-fix": CORPUS_V4, "heldout7-fix": CORPUS_V4, "heldout6-latest": CORPUS_V4}
SPLITS = {
    "heldout": (
        HERE / "heldout-cases.json",
        "3c4f0e34b7c0e89b69b77ccffbf275e53ebcdbc875a3fd7d7e1a852359696ca8",
    ),
    # Same held-out questions, rerun after fixing two pipeline bugs found by
    # reading the first held-out run (unscoped knowledge reads failing on the
    # 101-source corpus; shopper catalog ignoring accent-free title matching).
    # Not a clean held-out result: the first run's failures were viewed.
    "heldout-after-fix": (
        HERE / "heldout-cases.json",
        "3c4f0e34b7c0e89b69b77ccffbf275e53ebcdbc875a3fd7d7e1a852359696ca8",
    ),
    # Second held-out set, written blind after the understanding fixes
    # (fc94d80, 05dee60, 161f7ca); never used to tune the system.
    "heldout2": (
        HERE / "heldout2-cases.json",
        "359778fd64aa99fce6079db4a2e51daa7c083f190551772bd721a5b2d80a509b",
    ),
    # Same set, rerun after two fixes chosen by reading heldout2 failures
    # (94391c9, 0163bb6). Not a clean held-out result.
    "heldout2-after-fix": (
        HERE / "heldout2-cases.json",
        "359778fd64aa99fce6079db4a2e51daa7c083f190551772bd721a5b2d80a509b",
    ),
    # Third held-out set, written blind after rules-v3 (c90e62b) and the
    # follow-up topic fix (4e5936c); never used to tune the system.
    "heldout3": (
        HERE / "heldout3-cases.json",
        "a115aa78dc18f64e73192fec08141a10fa275db21c832c85b35072e01bd83256",
    ),
    # Fourth held-out set, written blind after the question-understanding
    # fixes (ad99bdd); never used to tune the system.
    "heldout4": (
        HERE / "heldout4-cases.json",
        "872ccad23b35f0b9fa6d738027a85920661b38a94a870f74df355ef7d599a8fd",
    ),
    # Same fourth set after fixes chosen by reading its failures: not clean.
    "heldout4-after-fix": (
        HERE / "heldout4-cases.json",
        "872ccad23b35f0b9fa6d738027a85920661b38a94a870f74df355ef7d599a8fd",
    ),
    # Third set again after a0106f2, whose fixes came from heldout4 failures
    # only (heldout3 had been read for ad99bdd, so it is not clean either).
    "heldout3-after-fix": (
        HERE / "heldout3-cases.json",
        "a115aa78dc18f64e73192fec08141a10fa275db21c832c85b35072e01bd83256",
    ),
    # Fifth held-out set, written blind after a0106f2 and 1e183e7, with
    # knowledge facts from the books-v4 corpus; never used to tune the system.
    "heldout5": (
        HERE / "heldout5-cases.json",
        "5780d1b6c1433bf062f8d381f52a2db1c50aed2e0c669615c4912b5960ce8bd9",
    ),
    # Sixth held-out set, written blind after 71efa1a and 20595a1, with
    # knowledge facts from the books-v4 corpus; never used to tune the system.
    "heldout6": (
        HERE / "heldout6-cases.json",
        "23d7e1cfa0eedcc4d15fa8973c51e9993ad8ea0dc849d52d25c08538fb21724e",
    ),
    # Seventh held-out set, written blind after the catalog fallback fix.
    "heldout7": (
        HERE / "heldout7-cases.json",
        "0e4a08e8330a158befeff9d9a7919695ae016ef8fa54904ad58dd894c6b77187",
    ),
    # heldout6 rerun after the fix it was used to diagnose (not blind).
    "heldout6-fix": (
        HERE / "heldout6-cases.json",
        "23d7e1cfa0eedcc4d15fa8973c51e9993ad8ea0dc849d52d25c08538fb21724e",
    ),
    # heldout7 rerun after the fix it was used to diagnose (not blind).
    "heldout7-fix": (
        HERE / "heldout7-cases.json",
        "0e4a08e8330a158befeff9d9a7919695ae016ef8fa54904ad58dd894c6b77187",
    ),
    # heldout6 rerun on dc372c0; "heldout6-fix" kept a stuck provider lease
    # from an interrupted run, so it gets a fresh budget account.
    "heldout6-latest": (
        HERE / "heldout6-cases.json",
        "23d7e1cfa0eedcc4d15fa8973c51e9993ad8ea0dc849d52d25c08538fb21724e",
    ),
    # Eighth held-out set, written blind after rules-v4 and the coverage check,
    # with knowledge facts only from the new books-v5 sections.
    "heldout8": (
        HERE / "heldout8-cases.json",
        "56c0de299085e44d30c09ca646b0cdfe1a2118675a6aa912fa08642a92cfa0c5",
    ),
    # heldout8 rerun after 7817e41: the first run was stopped at 210 of 480
    # cells because the coverage check used the call a draft repair needed.
    # Only error counts and the failing turns' messages were read.
    "heldout8-r2": (
        HERE / "heldout8-cases.json",
        "56c0de299085e44d30c09ca646b0cdfe1a2118675a6aa912fa08642a92cfa0c5",
    ),
    # heldout8 rerun after e21d1e4 (long notes reached the model as their
    # heading only). One repetition. The r2 answers and gold facts of about 10
    # failing cases were read while finding that bug, so this is no longer blind.
    "heldout8-r3": (
        HERE / "heldout8-cases.json",
        "56c0de299085e44d30c09ca646b0cdfe1a2118675a6aa912fa08642a92cfa0c5",
    ),
    "test-rerun": (
        ROOT / "evaluation" / "hybrid-20261202" / "test-cases.json",
        "4a1f623b92d20687688c3af7ba9d82c32a4c1087709d218b0bb540451a341013",
    ),
}


def runtime_env(split: str) -> dict[str, str]:
    corpus_id, index_id = SPLIT_CORPUS.get(split, (CORPUS_ID, INDEX_ID))
    return {
        "MODEL_RUNTIME_MODE": "required",
        "OPENAI_MODEL": MODEL,
        "OPENAI_ROUTING_MODEL": MODEL,
        "OPENAI_PLANNING_MODEL": MODEL,
        "OPENAI_SPECIALIST_MODEL": MODEL,
        "OPENAI_SYNTHESIS_MODEL": MODEL,
        "EMBEDDING_BACKEND": "openai",
        "OPENAI_EMBEDDING_MODEL": "text-embedding-3-small",
        "OPENAI_EMBEDDING_DIMENSIONS": "1536",
        "V2_CORPUS_VERSION_ID": corpus_id,
        "V2_INDEX_MANIFEST_ID": index_id,
        "V2_BUDGET_ACCOUNT_ID": f"hybrid-{split}-account-20261203",
        "OPENAI_CIRCUIT_FAILURE_THRESHOLD": "20",
        "OPENAI_MAX_CONCURRENCY": "1",
    }


def main(argv: list[str]) -> int:
    command, split, *rest = argv
    cases, sha = SPLITS[split]
    if not sha:
        raise SystemExit(f"{split}: case set hash is not frozen yet")
    os.environ.update(runtime_env(split))
    sys.path.insert(0, str(ROOT))
    os.chdir(ROOT)
    from app.core.config import Settings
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
            Settings().database_url,
            *rest,
        ]
    )


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
