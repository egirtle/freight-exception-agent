# Freight Exception Agent

An AI agent that helps a freight audit analyst review carrier invoices. It checks each invoice against contract rates, shipment records and fuel data, then routes it to **Approve**, **Dispute** or **Needs Review**. Disputes get a draft email, and an analyst makes every final decision. Nothing is ever sent.

Class project for ITP 4410, Operations Planning and Control, at Cal Poly San Luis Obispo. Team: Ethan Girtle, Bradley Resler and JT Wilcox. Built with help from Claude.

**All data is synthetic.** The carriers, contracts, shipments and invoices are invented.

## Public demo vs. full agent

| | Public demo (default) | Full agent |
|---|---|---|
| Reads invoices from | Structured copies (JSON) | The PDF, using Claude |
| Audit math and rules | Python | Python (same code) |
| Summaries and emails | Templates | Written by Claude |
| API key | Not needed | Your own |

## Run it

```bash
pip install -r requirements.txt
streamlit run app.py
```

To run the full agent on your own machine:

```bash
pip install -r requirements-agent.txt
export ANTHROPIC_API_KEY=your-key
PUBLIC_DEMO=0 streamlit run app.py
```

## How the full agent works

1. Claude reads the PDF and pulls out the fields as printed, leaving blanks empty.
2. Python checks for missing fields and confirms the extracted values appear in the PDF text.
3. Python recalculates each charge and applies the audit rules.
4. Claude writes the summary, and a dispute email or review note when needed.
5. A code check rejects Claude's answer if the outcome, amounts or reason codes don't match the audit.
6. An analyst approves or rejects each dispute.

It covers truckload, less-than-truckload (LTL), ocean, air and multi-leg shipments.

## Testing

The test set has 38 synthetic invoices, including duplicates, missing data and a prompt injection attempt. The final full-agent run matched the answer key on all 38 (`eval/agent_eval_results.csv`). These are test cases we made ourselves, so this isn't a measure of real-world accuracy.

```bash
python eval/run_tools_eval.py   # audit rules only, no API key
python eval/run_agent_eval.py   # full agent, uses your API key
```

## Limits

- Rate sheets are simplified compared with real carrier contracts.
- Tariffs and import duties aren't audited.
- The demo has no connection to a real freight or accounting system.

Map outlines: Natural Earth (public domain).
