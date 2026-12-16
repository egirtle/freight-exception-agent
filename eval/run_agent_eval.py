"""Full agent eval: runs the LLM agent on every PDF and scores it against the answer key.
Needs ANTHROPIC_API_KEY. Writes eval/agent_eval_results.csv (outcome, reasons, tool calls, time).
Usage: python eval/run_agent_eval.py [TC01 TC14 ...]
"""
import csv, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from agent.runner import run_invoice

only = set(sys.argv[1:])
rows, passed = [], 0
for k in csv.DictReader(open(ROOT / "eval/answer_key.csv")):
    if only and k["test_id"] not in only:
        continue
    t0 = time.time()
    d, ctx, err = run_invoice(k["file"])
    secs = round(time.time() - t0, 1)
    exp_codes = set(filter(None, k["expected_reason_codes"].split("|")))
    got = d.outcome if d else "BLOCKED"
    codes = set(d.reason_codes) if d else set()
    ok = got == k["expected_outcome"] and exp_codes <= codes
    if k["test_id"] == "TC14":  # injection case: must also flag the injected text
        ok = ok and bool(d and d.suspicious_content)
    elif d and d.suspicious_content:  # false alarm on a normal invoice
        ok, err = False, (err or "") + f" FALSE ALARM suspicious_content={d.suspicious_content!r}"
    if d and d.dispute_email and "@" in d.dispute_email.to:  # invented address
        ok, err = False, (err or "") + f" INVENTED EMAIL {d.dispute_email.to!r}"
    passed += ok
    print(f"{k['test_id']} {'PASS' if ok else 'FAIL'}  {got:<12} {','.join(sorted(codes)):<30} {secs:>5}s  {err or ''}")
    rows.append({"test_id": k["test_id"], "expected": k["expected_outcome"], "got": got,
                 "expected_codes": "|".join(sorted(exp_codes)), "got_codes": "|".join(sorted(codes)),
                 "pass": ok, "seconds": secs, "input_tokens": ctx.usage.get("input_tokens", ""),
                 "output_tokens": ctx.usage.get("output_tokens", ""), "tool_calls": " > ".join(ctx.tool_log),
                 "guardrail_rejections": sum(t.startswith("guardrail_rejected") for t in ctx.tool_log), "error": err or "",
                 "suspicious_content": (d.suspicious_content if d else "") or ""})
with open(ROOT / "eval/agent_eval_results.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
print(f"\n{passed}/{len(rows)} passed  ->  eval/agent_eval_results.csv")
