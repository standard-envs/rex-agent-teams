"""store.py on a run folder's own files."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import store


def test_a_ledger_row_with_a_line_separator_in_it_stays_one_line(tmp_path):
    s = store.FileStore(tmp_path)
    row = {"detail": "first second"}
    s.append_ledger(row)
    assert [json.loads(text) for _, text in s.ledger_lines() if text] == [row]
