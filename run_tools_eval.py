"""Tool-layer eval (no LLM): runs audit_invoice on each case's structured JSON, cross-checked
against the PDF text, then unit-tests the 'value not in document' check."""
import csv, json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from agent.tools import audit_invoice, extract_pdf_text

passed = total = 0
def report(tid, ok, r):
    global passed, total
    total += 1; passed += ok
    bt = f"${r['billed_total']:>9,.2f}" if r["billed_total"] is not None else "      n/a"
    et = f"${r['expected_total']:>9,.2f}" if r["expected_total"] is not None else "      n/a"
    print(f"{tid}  {'PASS' if ok else 'FAIL'}  got {r['recommendation']:<12} {','.join(r['reason_codes']):<28} billed {bt}  expected {et}")

for row in csv.DictReader(open(ROOT / "eval/answer_key.csv")):
    inv = json.loads((ROOT / "invoices" / row["file"].replace(".pdf", ".json")).read_text())
    r = audit_invoice(inv, source_text=extract_pdf_text(str(ROOT / "invoices" / row["file"])))
    exp_codes = set(filter(None, row["expected_reason_codes"].split("|"))) or {"CLEAN"}
    report(row["test_id"], r["recommendation"] == row["expected_outcome"] and exp_codes <= set(r["reason_codes"]), r)

# Guessed values must be caught: change one extracted value so it no longer matches the PDF
tc03 = json.loads((ROOT / "invoices/TC03_RF-21033.json").read_text())
text = extract_pdf_text(str(ROOT / "invoices/TC03_RF-21033.pdf"))
for tid, field, val in [("TV1", "pro_number", "RDG-70999"), ("TV2", "total", 1180.36)]:
    inv = dict(tc03, **{field: val})
    r = audit_invoice(inv, source_text=text)
    report(tid + f" (guessed {field})", r["recommendation"] == "NEEDS_REVIEW" and "VALUE_NOT_IN_DOCUMENT" in r["reason_codes"], r)
print(f"\n{passed}/{total} passed")
