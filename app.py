"""Streamlit front end: upload or pick invoices, run the agent, analyst approves disputes.
Run:  streamlit run app.py
"""
import csv
import html
import json
import os
import re
from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st

from agent import tools as T

ROOT = Path(__file__).parent
INV_DIR = ROOT / "invoices"
LOG = ROOT / "approvals_log.csv"
# Public demo is the default: offline audit only, no uploads, nothing written to disk.
# To run the full Claude agent on your own machine: PUBLIC_DEMO=0 plus your own ANTHROPIC_API_KEY.
PUBLIC = os.getenv("PUBLIC_DEMO", "1") != "0"

st.set_page_config(page_title="Freight Exception Agent", page_icon=":material/local_shipping:", layout="wide")

# ----------------------------------------------------------------------------- look
OUT = {  # outcome -> (label, color, material icon for the expander)
    "APPROVE": ("Approve", "#8fb996", ":material/check_circle:"),
    "DISPUTE": ("Dispute", "#d08a5a", ":material/gavel:"),
    "NEEDS_REVIEW": ("Needs Review", "#d4b062", ":material/visibility:"),
    "ERROR": ("Error", "#d07a7a", ":material/error:"),
}

# Thin line icons (24px grid, 1.75 stroke) used in place of emojis.
_ICONS = {
    "truck": '<path d="M3 6h11v10H3z"/><path d="M14 9h4l3 3.5V16h-7"/><circle cx="7" cy="17.5" r="1.8"/><circle cx="17" cy="17.5" r="1.8"/>',
    "file": '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/><path d="M9 13h6M9 17h4"/>',
    "calc": '<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M8 7h8"/><path d="M8 12h.01M12 12h.01M16 12h.01M8 16h.01M12 16h.01M16 16h.01"/>',
    "shield": '<path d="M12 3l7 3v5c0 4.5-3 8.3-7 10-4-1.7-7-5.5-7-10V6z"/><path d="M9 12l2 2 4-4"/>',
    "box": '<path d="M21 8l-9-5-9 5 9 5z"/><path d="M3 8v8l9 5 9-5V8"/><path d="M12 13v8"/>',
    "scale": '<path d="M12 4v16M7 20h10"/><path d="M5 8h14"/><path d="M5 8l-3 6a3 3 0 0 0 6 0z"/><path d="M19 8l-3 6a3 3 0 0 0 6 0z"/>',
    "eye": '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    "trend": '<path d="M3 17l6-6 4 4 8-8"/><path d="M15 7h6v6"/>',
    "alert": '<path d="M12 3l9.5 16.5h-19z"/><path d="M12 10v4M12 17h.01"/>',
    "search": '<circle cx="11" cy="11" r="6.5"/><path d="M20 20l-4.2-4.2"/>',
    "mail": '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 7l9 6 9-6"/>',
    "lock": '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
}


def icon(name: str, size: int = 18, color: str = "currentColor") -> str:
    return (f'<svg class="ico" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="{color}" '
            f'stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">{_ICONS[name]}</svg>')
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1&family=Inter:wght@300;400;500;600&family=JetBrains+Mono:wght@400;500&display=swap');

:root {
  --bg: #0a0a0b; --panel: rgba(255,252,245,.022); --panel-hi: rgba(255,252,245,.04);
  --line: rgba(236,228,214,.08); --line-hi: rgba(236,228,214,.16);
  --text: #ece6dc; --muted: #9a9389; --dim: #635e57;
  --gold: #c9a96e; --gold-hi: #e6cf9f; --gold-lo: #8a7148;
  --sage: #8fb996; --copper: #d08a5a; --ochre: #d4b062; --rose: #d07a7a; --slate: #8193a8;
  --serif: 'Instrument Serif', 'Times New Roman', serif; --mono: 'JetBrains Mono', ui-monospace, Menlo, monospace;
  --ease: cubic-bezier(.22,.8,.2,1);
}
@property --n { syntax: '<integer>'; initial-value: 0; inherits: false; }

html, body, [class*="css"], .stApp { font-family: 'Inter', sans-serif; font-weight: 400; }
.stApp { background: var(--bg); color: var(--text); }
::selection { background: rgba(201,169,110,.3); }

/* ---- backdrop: slow warm light + film grain ---- */
.stApp::before {
  content: ""; position: fixed; inset: -20%; z-index: 0; pointer-events: none;
  background:
    radial-gradient(38% 32% at 78% 4%, rgba(201,169,110,.13), transparent 70%),
    radial-gradient(34% 30% at 8% 30%, rgba(129,147,168,.08), transparent 70%),
    radial-gradient(30% 26% at 55% 95%, rgba(201,169,110,.05), transparent 70%);
  filter: blur(24px); animation: drift 40s ease-in-out infinite alternate;
}
.stApp::after {
  content: ""; position: fixed; inset: 0; z-index: 0; pointer-events: none; opacity: .5; mix-blend-mode: overlay;
  background-image: url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='160' height='160'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='.9' numOctaves='2' stitchTiles='stitch'/><feColorMatrix values='0 0 0 0 1  0 0 0 0 1  0 0 0 0 1  0 0 0 .05 0'/></filter><rect width='100%' height='100%' filter='url(%23n)'/></svg>");
}
@keyframes drift { 0% { transform: translate3d(0,0,0) scale(1); } 100% { transform: translate3d(-3%,2%,0) scale(1.06); } }
[data-testid="stAppViewContainer"] > .main, [data-testid="stMain"], section.main { position: relative; z-index: 1; }
header[data-testid="stHeader"] { background: transparent; }
[data-testid="stToolbar"], [data-testid="stDecoration"], footer, #MainMenu { visibility: hidden; }
/* keep the "open sidebar" arrow usable even though the rest of the toolbar is hidden */
[data-testid="stExpandSidebarButton"], [data-testid="stSidebarCollapsedControl"] { visibility: visible !important; }
[data-testid="stExpandSidebarButton"] { color: var(--gold) !important; border: 1px solid rgba(201,169,110,.45) !important;
  border-radius: 999px !important; background: rgba(10,10,11,.8) !important; }
[data-testid="stExpandSidebarButton"]:hover { color: var(--gold-hi) !important; border-color: var(--gold) !important; }
.block-container { padding-top: 2.4rem; max-width: 1380px; }
h1, h2, h3 { font-family: var(--serif) !important; font-weight: 400 !important; letter-spacing: 0; }

/* ---- motion ---- */
@keyframes rise { from { opacity: 0; transform: translateY(10px); } to { opacity: 1; transform: none; } }
@keyframes breathe { 0%,100% { opacity: 1; } 50% { opacity: .35; } }
@keyframes dash { to { stroke-dashoffset: -400; } }
@keyframes count { from { --n: 0; } }
@keyframes grow { from { transform: scaleX(0); } }
@keyframes rule { from { transform: scaleX(0); } }

/* ---- sidebar ---- */
[data-testid="stSidebar"] { background: rgba(12,12,13,.86); backdrop-filter: blur(20px); -webkit-backdrop-filter: blur(20px);
  border-right: 1px solid var(--line); }
[data-testid="stSidebar"] h3 { font-family: 'Inter', sans-serif !important; font-size: 10.5px !important; font-weight: 500 !important;
  text-transform: uppercase; letter-spacing: 3px !important; color: var(--gold) !important; margin-bottom: 2px; }
[data-testid="stSidebar"] hr { border-color: var(--line) !important; margin: 18px 0 !important; }
.brand { display: flex; align-items: center; gap: 14px; padding: 6px 0 18px; border-bottom: 1px solid var(--line); margin-bottom: 18px; }
.brand .logo { width: 42px; height: 42px; border-radius: 50%; display: grid; place-items: center; color: var(--gold);
  border: 1px solid rgba(201,169,110,.45); background: radial-gradient(circle at 30% 25%, rgba(201,169,110,.18), transparent 70%); }
.brand b { font-family: var(--serif); font-weight: 400; font-size: 22px; display: block; color: var(--text); line-height: 1.05; }
.brand span { font-size: 10px; color: var(--dim); letter-spacing: 2.5px; text-transform: uppercase; }
.status { display: grid; grid-template-columns: auto 1fr; gap: 8px 14px; font-size: 12px; color: var(--muted);
  border-top: 1px solid var(--line); border-bottom: 1px solid var(--line); padding: 12px 2px; margin: 10px 0 4px; }
.status b { color: var(--text); font-weight: 400; font-family: var(--mono); font-size: 11.5px; }
.dot { display: inline-block; width: 6px; height: 6px; border-radius: 50%; margin-right: 7px; vertical-align: 1px;
  animation: breathe 3.2s ease-in-out infinite; }
.ico { display: inline-block; vertical-align: -3px; flex: none; }

/* ---- hero ---- */
.hero { position: relative; overflow: hidden; border: 1px solid var(--line); border-radius: 4px; padding: 46px 52px 40px;
  margin-bottom: 30px; background: linear-gradient(160deg, rgba(201,169,110,.06), rgba(10,10,11,.4) 45%, rgba(129,147,168,.04));
  animation: rise 1s var(--ease) both; }
.hero::before { content: ""; position: absolute; left: 52px; right: 52px; top: 0; height: 1px;
  background: linear-gradient(90deg, transparent, var(--gold), transparent); transform-origin: center; animation: rule 1.6s var(--ease) both .2s; }
.hero-grid { display: grid; grid-template-columns: 1.4fr 1fr; gap: 36px; align-items: center; position: relative; z-index: 1; }
.kicker { display: inline-flex; align-items: center; gap: 12px; color: var(--gold); font-weight: 500; letter-spacing: 3.5px; font-size: 10.5px; }
.kicker::before { content: ""; width: 28px; height: 1px; background: var(--gold); }
.hero h1 { font-size: 72px !important; line-height: .98; margin: 18px 0 16px !important; padding: 0 !important; color: var(--text) !important; }
.hero h1 em { font-style: italic; color: var(--gold-hi); }
.hero p { color: var(--muted); margin: 0; font-size: 15px; line-height: 1.75; max-width: 560px; font-weight: 300; }
.route { width: 100%; height: auto; overflow: visible; }
.route .track { stroke: rgba(236,228,214,.10); stroke-width: 1; fill: none; }
.route .flow { stroke: url(#rg); stroke-width: 1.2; fill: none; stroke-dasharray: 2 7; animation: dash 9s linear infinite; }
.route .comet { stroke: var(--gold-hi); stroke-width: 3; stroke-linecap: round; fill: none; stroke-dasharray: 3 105;
  filter: drop-shadow(0 0 4px rgba(230,207,159,.9)) drop-shadow(0 0 10px rgba(201,169,110,.6)); animation: comet 6s cubic-bezier(.55,0,.45,1) infinite; }
@keyframes comet { from { stroke-dashoffset: 3; } to { stroke-dashoffset: -100; } }
.route .halo { fill: none; stroke: var(--gold); stroke-width: 1; opacity: 0; animation: halo 6s ease-out infinite; }
@keyframes halo { 0%,86% { opacity: 0; r: 6; } 91% { opacity: .8; } 100% { opacity: 0; r: 22; } }
.route .node { fill: var(--bg); stroke-width: 1.2; }
.route text { font-family: 'Inter', sans-serif; font-size: 8.5px; fill: var(--dim); letter-spacing: 2.5px; }
.route-wrap { position: relative; }
.stages { display: flex; gap: 22px; flex-wrap: wrap; margin-top: 30px; padding-top: 18px; border-top: 1px solid var(--line); }
.stage { font-size: 12px; color: var(--muted); letter-spacing: .5px; opacity: 0; animation: rise .8s var(--ease) both; }
.stage i { font-style: italic; font-family: var(--serif); font-size: 15px; color: var(--gold); margin-right: 7px; }

/* ---- panels ---- */
.glass { background: var(--panel); border: 1px solid var(--line); border-radius: 4px; padding: 28px 28px 26px;
  animation: rise .9s var(--ease) both; transition: border-color .4s ease, background .4s ease; }
.glass:hover { border-color: var(--line-hi); background: var(--panel-hi); }

/* ---- KPIs ---- */
.kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 0; margin: 8px 0 22px; border: 1px solid var(--line); border-radius: 4px;
  background: var(--panel); }
.kpi { position: relative; padding: 24px 26px 22px; animation: rise .9s var(--ease) both; border-right: 1px solid var(--line);
  transition: background .4s ease; }
.kpi:last-child { border-right: none; }
.kpi:hover { background: var(--panel-hi); }
.kpi::before { content: ""; position: absolute; left: 26px; top: -1px; width: 22px; height: 1px; background: var(--accent, var(--gold)); }
.kpi .v { font-family: var(--serif); font-size: clamp(34px, 3.3vw, 52px); padding-right: 30px; font-weight: 400; color: var(--text); line-height: 1; letter-spacing: -.5px; }
.kpi .v.count { animation: count 1.8s var(--ease) both; counter-reset: n var(--n); }
.kpi .v.count::after { content: counter(n); }
.kpi .l { color: var(--muted); font-size: 10.5px; margin-top: 12px; text-transform: uppercase; letter-spacing: 2.5px; font-weight: 500; }
.kpi .ic { position: absolute; right: 22px; top: 22px; color: var(--accent, var(--gold)); opacity: .75; }
.kpi.hot .v { color: var(--gold-hi); font-style: italic; }

/* ---- outcome mix ---- */
.mix { display: flex; height: 3px; overflow: hidden; background: rgba(255,255,255,.05); margin: 0 0 12px; gap: 3px;
  transform-origin: left; animation: grow 1.6s var(--ease) both .2s; }
.mix span { height: 100%; }
.legend { display: flex; gap: 26px; flex-wrap: wrap; font-size: 11px; color: var(--muted); margin-bottom: 26px; letter-spacing: 1.5px; text-transform: uppercase; }
.legend b { color: var(--text); font-family: var(--serif); font-weight: 400; font-size: 17px; margin-left: 6px; letter-spacing: 0; vertical-align: -1px; }
.legend i { display: inline-block; width: 6px; height: 6px; border-radius: 50%; margin-right: 9px; vertical-align: 1px; }

/* ---- pills, chips ---- */
.pill { display: inline-flex; align-items: center; gap: 8px; padding: 3px 11px 3px 9px; border-radius: 999px; font-size: 10.5px;
  font-weight: 500; letter-spacing: 1.6px; text-transform: uppercase; border: 1px solid; white-space: nowrap; }
.pill .pd { width: 5px; height: 5px; border-radius: 50%; background: currentColor; animation: breathe 3.2s ease-in-out infinite; }
.code { font-family: var(--mono); font-size: 11px; color: var(--muted); letter-spacing: .2px; }
.chips { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin: 8px 0 18px; }
.chip { border: 1px solid var(--line); color: var(--muted); border-radius: 999px; padding: 4px 12px; font-size: 11px; letter-spacing: .4px; }
.chip.bad { border-color: rgba(208,122,122,.5); color: #e2a3a3; }
.chip.ok { border-color: rgba(143,185,150,.5); color: #b3d3b8; }

/* ---- tables ---- */
.tblwrap { width: 100%; overflow-x: auto; border-radius: 4px; }
.tbl { width: 100%; border-collapse: separate; border-spacing: 0; background: var(--panel); border: 1px solid var(--line);
  border-radius: 4px; overflow: hidden; font-size: 13.5px; }
.tbl th { text-align: left; color: var(--dim); font-weight: 500; font-size: 10px; text-transform: uppercase; letter-spacing: 2.2px;
  padding: 15px 14px; border-bottom: 1px solid var(--line); white-space: nowrap; }
.tbl td { padding: 14px 14px; border-bottom: 1px solid rgba(236,228,214,.05); color: var(--text); transition: background .3s ease; }
.tbl tr.row { animation: rise .7s var(--ease) both; }
.tbl tr.row:hover td { background: rgba(201,169,110,.035); }
.tbl tr.row td:first-child { box-shadow: inset 2px 0 0 var(--rc, transparent); }
.tbl tr:last-child td { border-bottom: none; }
.tbl td b { font-family: var(--serif); font-weight: 400; font-size: 18px; }
.tbl td.num { text-align: right; font-variant-numeric: tabular-nums; font-family: var(--mono); font-size: 12.5px; color: #d6d0c6; }
.tbl td.over { color: var(--gold-hi); }

/* ---- callouts, money, sections ---- */
.callout { display: flex; gap: 12px; align-items: flex-start; border-radius: 4px; padding: 14px 18px; margin: 12px 0; font-size: 13.5px; line-height: 1.65; }
.callout .ico { margin-top: 2px; }
.callout.warn { background: rgba(212,176,98,.05); border: 1px solid rgba(212,176,98,.28); color: #ddc791; }
.callout.alert { background: rgba(208,122,122,.05); border: 1px solid rgba(208,122,122,.32); color: #e2a8a8; }
.summary { color: #d6d0c6; font-size: 15px; line-height: 1.7; font-weight: 300; }
.money { display: grid; grid-template-columns: repeat(3, 1fr); margin: 16px 0 16px; border: 1px solid var(--line); border-radius: 4px; }
.money div { color: var(--dim); font-size: 10px; text-transform: uppercase; letter-spacing: 2.2px; font-weight: 500; padding: 14px 18px;
  border-right: 1px solid var(--line); }
.money div:last-child { border-right: none; }
.money b { display: block; font-family: var(--serif); font-weight: 400; font-size: 32px; color: var(--text); letter-spacing: 0;
  text-transform: none; margin-top: 6px; }
.money b.over { color: var(--gold-hi); font-style: italic; }
.section { display: flex; align-items: baseline; gap: 14px; font-family: var(--serif); font-size: 32px; font-weight: 400;
  color: var(--text); margin: 34px 0 16px; }
.section::after { content: ""; flex: 1; height: 1px; background: linear-gradient(90deg, var(--line-hi), transparent); transform: translateY(-8px); }
.section.sm { font-size: 20px; margin: 24px 0 10px; gap: 10px; align-items: center; }
.section.sm::after { transform: none; }
.section .ico { color: var(--gold); }

/* ---- agent timeline ---- */
.tl { display: flex; flex-wrap: wrap; align-items: center; margin: 4px 0 8px; }
.tl .st { display: flex; align-items: center; gap: 9px; font-family: var(--mono); font-size: 11px; color: var(--muted);
  padding: 5px 0; animation: rise .6s var(--ease) both; }
.tl .st b { display: grid; place-items: center; width: 22px; height: 22px; border-radius: 50%; font-family: var(--serif); font-style: italic;
  font-weight: 400; font-size: 13px; border: 1px solid rgba(201,169,110,.4); color: var(--gold); }
.tl .st.ok { color: #b3d3b8; } .tl .st.ok b { border-color: rgba(143,185,150,.55); color: var(--sage); }
.tl .st.bad { color: #e2a8a8; } .tl .st.bad b { border-color: rgba(208,122,122,.55); color: var(--rose); }
.tl .ln { width: 26px; height: 1px; margin: 0 10px; background: linear-gradient(90deg, rgba(201,169,110,.5), rgba(201,169,110,.1)); }

/* ---- empty state ---- */
.feat { display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; margin-top: 8px; }
.feat .glass h4 { font-family: var(--serif); font-weight: 400; margin: 20px 0 8px; font-size: 26px; color: var(--text); }
.feat .glass p { color: var(--muted); font-size: 13.5px; line-height: 1.7; margin: 0; font-weight: 300; }
.feat .glass .em { width: 46px; height: 46px; border-radius: 50%; display: grid; place-items: center; color: var(--gold);
  border: 1px solid rgba(201,169,110,.35); }
.feat .num { font-family: var(--serif); font-style: italic; color: var(--dim); font-size: 15px; float: right; }

/* ---- streamlit widgets ---- */
div[data-testid="stExpander"] { border: 1px solid var(--line) !important; border-radius: 4px !important; background: var(--panel) !important;
  overflow: hidden; transition: border-color .4s ease, background .4s ease; }
div[data-testid="stExpander"]:hover { border-color: var(--line-hi) !important; background: var(--panel-hi) !important; }
div[data-testid="stExpander"] details { border: none !important; }
div[data-testid="stExpander"] summary { padding-top: 16px; padding-bottom: 16px; }
div[data-testid="stExpander"] summary p { font-size: 14px; letter-spacing: .3px; }
[class*="st-key-inv_DISPUTE"] div[data-testid="stExpander"] { box-shadow: inset 2px 0 0 var(--copper); }
[class*="st-key-inv_APPROVE"] div[data-testid="stExpander"] { box-shadow: inset 2px 0 0 var(--sage); }
[class*="st-key-inv_NEEDS_REVIEW"] div[data-testid="stExpander"] { box-shadow: inset 2px 0 0 var(--ochre); }
[class*="st-key-inv_ERROR"] div[data-testid="stExpander"] { box-shadow: inset 2px 0 0 var(--rose); }
[class*="st-key-inv_DISPUTE"] summary [data-testid="stExpanderIcon"] { color: var(--copper) !important; }
[class*="st-key-inv_APPROVE"] summary [data-testid="stExpanderIcon"] { color: var(--sage) !important; }
[class*="st-key-inv_NEEDS_REVIEW"] summary [data-testid="stExpanderIcon"] { color: var(--ochre) !important; }
[class*="st-key-inv_ERROR"] summary [data-testid="stExpanderIcon"] { color: var(--rose) !important; }
.stButton > button { border-radius: 999px; font-weight: 500; letter-spacing: 1.8px; text-transform: uppercase; font-size: 11.5px;
  border: 1px solid var(--line-hi); background: transparent; color: var(--text); padding: 10px 22px;
  transition: background .35s ease, border-color .35s ease, color .35s ease, box-shadow .35s ease; }
.stButton > button:hover { border-color: var(--gold); color: var(--gold-hi); }
.stButton > button[kind="primary"], .stButton > button[data-testid="stBaseButton-primary"] {
  background: linear-gradient(180deg, #d9bd86, #b8955a); border: 1px solid #e6cf9f; color: #17130d;
  box-shadow: 0 10px 30px -14px rgba(201,169,110,.7), inset 0 1px 0 rgba(255,255,255,.35); }
.stButton > button[kind="primary"]:hover, .stButton > button[data-testid="stBaseButton-primary"]:hover {
  color: #17130d; box-shadow: 0 14px 40px -12px rgba(201,169,110,.9), inset 0 1px 0 rgba(255,255,255,.35); filter: brightness(1.05); }
[data-testid="stProgress"] > div > div > div > div { background: linear-gradient(90deg, var(--gold-lo), var(--gold-hi)) !important; }
[data-testid="stProgress"] > div > div > div { height: 2px !important; }
div[data-baseweb="select"] > div, .stTextInput input, .stTextArea textarea, .stNumberInput input {
  background: rgba(255,252,245,.025) !important; border-radius: 4px !important; }
div[data-baseweb="select"] > div { border-color: var(--line) !important; }
.stTextArea textarea { font-family: var(--mono); font-size: 12.5px; line-height: 1.7; }
.stMultiSelect span[data-baseweb="tag"], span[data-baseweb="tag"][role="button"], [data-testid="stMultiSelectTagsContainer"] span[data-tag] { background-color: transparent !important;
  border: 1px solid rgba(201,169,110,.4) !important; border-radius: 999px !important; color: var(--gold-hi) !important; font-family: var(--mono); font-size: 11px; }
.stMultiSelect span[data-baseweb="tag"] span, [data-testid="stMultiSelectTagsContainer"] span[data-tag] * { color: var(--gold-hi) !important; fill: var(--gold-hi) !important; }
[data-testid="stWidgetLabel"] p { font-size: 11px !important; text-transform: uppercase; letter-spacing: 2px; color: var(--muted) !important; font-weight: 500; }
[data-testid="stImage"] img { border-radius: 2px; box-shadow: 0 30px 60px -24px rgba(0,0,0,.9), 0 0 0 1px rgba(236,228,214,.08); }
[data-testid="stImageCaption"], [data-testid="caption"] { font-family: var(--serif); font-style: italic; font-size: 14px !important; }
[data-testid="stFileUploaderDropzone"] { background: transparent; border: 1px dashed var(--line-hi); border-radius: 4px; }
[data-testid="stCaptionContainer"] { color: var(--dim) !important; line-height: 1.6; }
.lanes { border: 1px solid var(--line); border-radius: 4px; background: var(--panel); animation: rise .9s var(--ease) both; }
.lane { padding: 15px 18px; border-bottom: 1px solid var(--line); display: grid; grid-template-columns: 1fr auto; gap: 4px 12px; align-items: baseline; }
.lane:last-child { border-bottom: none; }
.lane .nm { font-family: var(--serif); font-size: 19px; color: var(--text); }
.lane .nm i { font-style: normal; color: var(--gold); margin: 0 8px; font-family: 'Inter', sans-serif; font-size: 13px; }
.lane .sub { grid-column: 1 / -1; font-size: 11px; color: var(--dim); letter-spacing: 1.4px; text-transform: uppercase; }
.lane .sub b { color: var(--muted); font-family: var(--mono); font-weight: 400; letter-spacing: 0; text-transform: none; font-size: 11.5px; }
.lane .var { font-family: var(--mono); font-size: 12px; }
.mbar { grid-column: 1 / -1; position: relative; height: 2px; background: rgba(236,228,214,.08); margin-top: 8px; }
.mbar span { position: absolute; left: 0; top: 0; height: 2px; transform-origin: left; animation: grow 1.4s var(--ease) both .3s; }
.mbar em { position: absolute; top: -4px; width: 1px; height: 10px; background: var(--text); opacity: .6; }
.route-line { display: flex; flex-wrap: wrap; align-items: baseline; gap: 6px 18px; margin: 4px 0 2px; padding: 12px 0 2px; border-top: 1px solid var(--line); }
.route-line .rt { font-family: var(--serif); font-size: 19px; color: var(--text); }
.route-line .rt i { font-style: normal; color: var(--gold); margin: 0 8px; font-family: 'Inter', sans-serif; font-size: 13px; }
.route-line .mi { font-size: 10.5px; color: var(--dim); letter-spacing: 1.6px; text-transform: uppercase; }
.route-line .mi b { font-family: var(--mono); color: var(--muted); font-weight: 400; letter-spacing: 0; text-transform: none; font-size: 12px; margin-left: 4px; }
[data-testid="stDeckGlJsonChart"] { border: 1px solid var(--line); border-radius: 4px; overflow: hidden; animation: rise .9s var(--ease) both; }
.foot { margin-top: 56px; padding: 22px 0 8px; border-top: 1px solid var(--line); display: flex; justify-content: space-between;
  gap: 20px; flex-wrap: wrap; color: var(--dim); font-size: 11px; letter-spacing: 1.8px; text-transform: uppercase; }
.foot em { font-family: var(--serif); font-style: italic; text-transform: none; letter-spacing: 0; font-size: 15px; color: var(--muted); }

@media (max-width: 1100px) { .hero-grid { grid-template-columns: 1fr; } .kpis { grid-template-columns: repeat(2, 1fr); } .feat { grid-template-columns: 1fr; } }
.tbl .phone { display: none; }
@media (max-width: 640px) {   /* phones */
  .hero { padding: 30px 22px 26px; }
  .hero::before { left: 22px; right: 22px; }
  .hero h1 { font-size: 54px !important; }
  .kicker { letter-spacing: 1.8px; }
  .tbl th { padding-left: 10px; padding-right: 10px; letter-spacing: 1px; }
  .tbl td { padding: 12px 10px; }
  .tbl td.code { font-size: 10.5px; }
  .tbl .phone { display: block; margin-top: 7px; font-size: 10px; overflow-wrap: anywhere; }   /* reason sits under the outcome */
  .tblwrap .tbl th:nth-child(3), .tblwrap .tbl td:nth-child(3),
  .tblwrap .tbl th:nth-child(4), .tblwrap .tbl td:nth-child(4),
  .tblwrap .tbl th:nth-child(5), .tblwrap .tbl td:nth-child(5) { display: none; }   /* billed and contract stay in the invoice detail */
  .tblwrap .tbl .pill { letter-spacing: .6px; padding-left: 7px; padding-right: 8px; white-space: nowrap; }
  :not(.tblwrap) > .tbl th:nth-child(5), :not(.tblwrap) > .tbl td:nth-child(5) { display: none; }   /* rate basis */
  .money div { padding: 12px 10px; letter-spacing: .8px; font-size: 9px; }
  .money b { font-size: 23px; }
}
@media (prefers-reduced-motion: reduce) { *, *::before, *::after { animation: none !important; transition: none !important; } }
</style>
""", unsafe_allow_html=True)


def pill(outcome: str) -> str:
    label, color, _ = OUT.get(outcome, OUT["ERROR"])
    return (f'<span class="pill" style="color:{color};border-color:{color}55;background:transparent">'
            f'<span class="pd"></span>{label}</span>')


def money(x) -> str:
    if x is None:
        return "—"
    return f"−${abs(x):,.2f}" if x < 0 else f"${x:,.2f}"


def template_email(r: dict, d: dict) -> dict:
    """Offline mode has no LLM, so build the dispute draft from the audit lines (same facts the agent would cite)."""
    j = INV_DIR / r["file"].replace(".pdf", ".json")
    inv = json.loads(j.read_text()) if j.exists() else {}
    carrier = inv.get("carrier") or (inv.get("scac") or "Carrier")
    ref_name = {"OCEAN": "B/L", "AIR": "AWB"}.get(str(inv.get("mode") or "").upper(), "PRO")
    ref = inv.get("pro_number") or "n/a"
    a = r.get("audit") or {}
    if "DUPLICATE" in d["reason_codes"]:
        detail = next((f["detail"] for f in a.get("flags", []) if f["code"] == "DUPLICATE"), "This shipment was already paid.")
        body = (f"Hello {carrier} billing team,\n\nInvoice {d['invoice_number']} ({ref_name} {ref}) duplicates a bill we have "
                f"already paid: {detail}.\n\nPlease cancel invoice {d['invoice_number']} and confirm no further payment is due.")
    else:
        lines = [f"- {l['code']}: billed {money(l['billed'])}, contract {money(l['expected'])}, difference {money(l['variance'])} "
                 f"({l['basis']})" for l in a.get("lines", []) if (l.get("variance") or 0) > 0]
        flags = [f"- {f['detail']}" for f in a.get("flags", []) if f["severity"] == "dispute" and f["code"] not in
                 ("RATE_VARIANCE", "FUEL_VARIANCE", "ACCESSORIAL_VARIANCE")]
        body = (f"Hello {carrier} billing team,\n\nWe audited invoice {d['invoice_number']} ({ref_name} {ref}) against our "
                f"contract and found the following:\n" + "\n".join(flags + lines) +
                f"\n\nBilled total: {money(d.get('billed_total'))}\nCorrected total per contract: {money(d.get('expected_total'))}"
                f"\n\nPlease send a corrected invoice for {money(d.get('expected_total'))}.")
    body += "\n\nThank you,\nFreight Audit & Pay"
    return {"to": f"{carrier} billing (address from vendor master)",
            "subject": f"Dispute: invoice {d['invoice_number']} ({ref_name} {ref})", "body": body}


def keyed(key: str):
    """Container with a CSS hook (st-key-<key>); falls back to a plain container on older Streamlit."""
    try:
        return st.container(key=key)
    except TypeError:
        return st.container()


@st.cache_data(show_spinner=False)
def invoice_image(name: str, mtime: float):
    """First page of the invoice PDF as an image (None if it can't be rendered here)."""
    try:
        import pdfplumber
        with pdfplumber.open(str(INV_DIR / name)) as pdf:
            pg = pdf.pages[0]
            words = pg.extract_words()
            body = [w for w in words if w["bottom"] < pg.height * 0.85]  # skip the footer line
            bottom = min(pg.height, (max(w["bottom"] for w in body) if body else pg.height) + 36)
            return pg.crop((0, 0, pg.width, bottom)).to_image(resolution=130).original
    except Exception:
        return None


# ----------------------------------------------------------------------------- lanes / miles
CITIES = {r["code"]: (r["name"], float(r["lat"]), float(r["lon"]))   # code -> (name, lat, lon)
          for r in csv.DictReader(open(ROOT / "data" / "cities.csv", encoding="utf-8"))}
_BY_NAME = {v[0].lower(): k for k, v in CITIES.items()}
SEVERITY = {"ERROR": 3, "DISPUTE": 2, "NEEDS_REVIEW": 1, "APPROVE": 0}


def route_info(r: dict):
    """Origin, destination, reference miles and billed miles for one result (None if unknown)."""
    j = INV_DIR / r["file"].replace(".pdf", ".json")
    inv = json.loads(j.read_text()) if j.exists() else {}
    pro = (r.get("audit") or {}).get("pro_number") or inv.get("pro_number")
    o = d = None
    if pro:
        shp = T.lookup_shipment(pro)
        if shp.get("found"):
            o, d = shp["origin"], shp["destination"]
    if not (o and d):  # fall back to the city names printed on the invoice
        o = _BY_NAME.get(str(inv.get("origin", "")).lower())
        d = _BY_NAME.get(str(inv.get("destination", "")).lower())
    if o not in CITIES or d not in CITIES:
        return None
    try:  # the audit tables only know domestic lanes; anything else is unknown, not an error
        ref = T.get_lane_miles(o, d)
        k = T.lookup_contract(inv.get("scac") or (r.get("audit") or {}).get("scac") or "", o, d)
    except ValueError:
        ref, k = {}, {}
    mode = (k.get("mode") if k.get("found") else None) or str(inv.get("mode", "TL")).upper()
    billed = None
    for f in (r.get("audit") or {}).get("flags", []):  # what the audit actually compared
        m = re.search(r"Billed (\d+) miles", f.get("detail", ""))
        if m:
            billed = int(m.group(1))
    if billed is None:
        billed = inv.get("billed_miles")
    extra = None
    if mode == "OCEAN" and inv.get("containers"):
        extra = ("Equipment", f"{inv['containers']} x {inv.get('container_type') or ''}".strip())
    elif mode == "AIR" and inv.get("chargeable_weight_kg") is not None:
        extra = ("Chargeable", f"{inv['chargeable_weight_kg']:g} kg")
    return {"o": o, "d": d, "ref": ref.get("miles") if ref.get("found") else None, "billed": billed, "mode": mode,
            "extra": extra, "pro": pro}


def miles_delta(info: dict) -> str:
    if not info or info["billed"] is None or not info["ref"]:
        return ""
    pct = (info["billed"] - info["ref"]) / info["ref"]
    return f"{pct:+.1%}"


# ----------------------------------------------------------------------------- sidebar
with st.sidebar:
    st.markdown('<div class="brand"><div class="logo">' + icon("truck", 19) + '</div><div><b>Freight Exception</b>'
                '<span>Audit Agent</span></div></div>', unsafe_allow_html=True)
    st.markdown("### Run settings")
    if PUBLIC:
        mode = "Offline: tools only"
        st.markdown("""<div class="status">
            <span>Mode</span><b>public demo</b>
            <span>Audit</span><b>rules in code</b>
            <span>Data</span><b>synthetic</b>
        </div>""", unsafe_allow_html=True)
        st.caption("This demo runs the audit rules on structured copies of the invoices. The full agent adds "
                   "Claude, which reads the PDFs and writes the summaries and dispute emails.")
    else:
        from agent.runner import provider_ready
        provider, has_key = provider_ready()
        mode = st.radio("Mode", ["Agent (LLM + tools)", "Offline: tools only"],
                        index=0 if has_key else 1,
                        help="Offline mode skips the LLM and audits the structured JSON copy of each "
                             "invoice. Use it as a demo backup.")
        model = os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5")
        key_c = "#8fb996" if has_key else "#d07a7a"
        st.markdown(f"""<div class="status">
            <span>Provider</span><b>{html.escape(provider)}</b>
            <span>API key</span><b><span class="dot" style="background:{key_c};color:{key_c}"></span>{'found' if has_key else 'missing'}</b>
            <span>Model</span><b>{html.escape(model or '—')}</b>
            <span>Diesel</span><b>{'live EIA API' if os.getenv('USE_LIVE_EIA') == '1' else 'synthetic index'}</b>
        </div>""", unsafe_allow_html=True)
    st.divider()
    st.markdown("### Business rules")
    tol_usd = st.number_input("Dispute tolerance ($)", min_value=0.0, max_value=500.0, step=1.0,
                              value=float(T.TOTAL_TOLERANCE_USD), format="%.2f",
                              help="A total overcharge at or below this amount is approved instead of disputed.")
    tol_mi = st.slider("Miles tolerance (%)", min_value=0, max_value=10, step=1,
                       value=int(round(T.MILES_TOLERANCE_PCT * 100)),
                       help="Billed miles may exceed the reference miles by this much before it's disputed.")
    T.TOTAL_TOLERANCE_USD, T.MILES_TOLERANCE_PCT = float(tol_usd), tol_mi / 100
    st.caption("Applies to this session's audits; hit Run audit again after changing. "
               "Permanent changes need Transportation manager approval (see SOP).")
    st.divider()
    if not PUBLIC:
        st.markdown("### Upload")
        up = st.file_uploader("Upload invoice PDFs", type="pdf", accept_multiple_files=True, label_visibility="collapsed")
        for f in up or []:
            (INV_DIR / f.name).write_bytes(f.getbuffer())
        st.divider()
    st.caption("Synthetic data, built for a class project. Nothing is ever sent to a carrier: "
               "an analyst approves every dispute.")

# ----------------------------------------------------------------------------- header + run
stages = ["Read", "Look up", "Do", "Judge", "Control"]
stage_html = "".join(f'<span class="stage" style="animation-delay:{.6 + i * .15:.2f}s"><i>{i + 1}.</i>{s}</span>'
                     for i, s in enumerate(stages))
st.markdown(f"""
<div class="hero"><div class="hero-grid">
  <div>
    <span class="kicker">AI Freight Audit · {"Public Demo · Audit Rules Only" if PUBLIC else "Claude + Deterministic Tools"}</span>
    <h1>Freight <em>Exception</em><br>Agent</h1>
    <p>Reads carrier invoices, re-rates every charge against the contract, and routes each one to
       Approve, Dispute or Needs Review. The math is code; the analyst makes the final call.</p>
    <div class="stages">{stage_html}</div>
  </div>
  <div class="route-wrap">
    <svg class="route" viewBox="0 0 360 160" xmlns="http://www.w3.org/2000/svg">
      <defs><linearGradient id="rg" x1="0" x2="1"><stop offset="0" stop-color="#8193a8"/><stop offset="1" stop-color="#c9a96e"/></linearGradient></defs>
      <path class="track" d="M 20 120 C 90 120, 110 40, 180 40 S 270 120, 340 70"/>
      <path class="flow" d="M 20 120 C 90 120, 110 40, 180 40 S 270 120, 340 70"/>
      <path class="comet" pathLength="100" d="M 20 120 C 90 120, 110 40, 180 40 S 270 120, 340 70"/>
      <circle class="halo" cx="340" cy="70" r="6"/>
      <circle class="node" cx="20" cy="120" r="5" stroke="#8193a8"/>
      <circle class="node" cx="180" cy="40" r="5" stroke="#9a9389"/>
      <circle class="node" cx="340" cy="70" r="5" stroke="#c9a96e"/>
      <text x="4" y="145">INVOICE</text><text x="150" y="22">CONTRACT</text><text x="300" y="98">DECISION</text>
    </svg>
  </div>
</div></div>
""", unsafe_allow_html=True)

pdfs = sorted(p.name for p in INV_DIR.glob("*.pdf"))


MODE_LABEL = {"TL": "Truckload (TL)", "LTL": "Less-than-truckload (LTL)", "OCEAN": "Ocean (FCL)", "AIR": "Air freight"}
LEG_REFS = {row["ref"].upper() for row in csv.DictReader(open(ROOT / "data" / "shipment_legs.csv", encoding="utf-8"))}


def mode_of(name: str) -> str:
    """TL / LTL / OCEAN / AIR for an invoice file, from its structured copy and the carrier contract."""
    j = INV_DIR / name.replace(".pdf", ".json")
    try:
        inv = json.loads(j.read_text()) if j.exists() else {}
    except Exception:
        inv = {}
    m = str(inv.get("mode") or "").upper()
    if m in ("OCEAN", "AIR", "TL", "LTL"):
        return m
    try:
        shp = T.lookup_shipment(inv.get("pro_number") or "") if inv.get("pro_number") else {}
        if shp.get("found"):
            k = T.lookup_contract(inv.get("scac") or shp["scac"], shp["origin"], shp["destination"])
            if k.get("found"):
                return k["mode"]
    except Exception:
        pass
    # no shipment match: use the carrier's contract type if it only runs one mode (e.g. an LTL-only carrier)
    modes = {r["mode"] for r in csv.DictReader(open(ROOT / "data" / "contract_rates.csv", encoding="utf-8"))
             if r["scac"] == str(inv.get("scac") or "").upper()}
    if len(modes) == 1:
        return modes.pop()
    return "LTL" if inv.get("billed_weight_lbs") and not inv.get("billed_miles") else "TL"


def is_multimodal(name: str) -> bool:
    j = INV_DIR / name.replace(".pdf", ".json")
    try:
        return str(json.loads(j.read_text()).get("pro_number") or "").upper() in LEG_REFS
    except Exception:
        return False


# Demo set: every mode (truck, LTL, ocean, air, ocean + truck) and every outcome (3 approve, 4 dispute, 3 review)
DEMO = ["TC01", "TC05", "TC12", "TC14", "TC15", "TC23", "TC26", "TC28", "TC33", "TC36"]
demo = [p for p in pdfs if p.split("_")[0] in DEMO]
MODES = {p: mode_of(p) for p in pdfs}
BATCHES = {f"Demo set ({len(demo)})": demo, f"All ({len(pdfs)})": pdfs}
for code in ("TL", "LTL", "OCEAN", "AIR"):
    sel = [p for p in pdfs if MODES[p] == code]
    BATCHES[f"{MODE_LABEL[code]} ({len(sel)})"] = sel
multi = [p for p in pdfs if is_multimodal(p)]
BATCHES[f"Multimodal ({len(multi)})"] = multi
BATCHES["Pick my own"] = None
c_pick, c_btn = st.columns([5, 1], vertical_alignment="bottom")
with c_pick:
    batch = st.radio("Invoices to audit", list(BATCHES), index=0, horizontal=True)
    if BATCHES[batch] is None:
        picked = st.multiselect("Choose invoices", pdfs, default=[p for p in pdfs if p.split("_")[0] in DEMO])
    else:
        picked = BATCHES[batch]
        st.caption(f"{len(picked)} invoices: " + ", ".join(p.split("_")[0] for p in picked))
run = c_btn.button("Run audit", type="primary", disabled=not picked, use_container_width=True)

if run:
    results = []
    bar = st.progress(0.0, text="Starting…")
    for i, name in enumerate(picked):
        bar.progress(i / len(picked), text=f"Auditing {name}  ({i + 1} of {len(picked)})")
        if mode.startswith("Agent"):
            from agent.runner import run_invoice
            decision, ctx, err = run_invoice(name)
            audit = ctx.audit_results[-1] if ctx.audit_results else None
            results.append({"file": name, "decision": decision.model_dump() if decision else None,
                            "audit": audit, "tool_log": ctx.tool_log, "error": err,
                            "usage": dict(getattr(ctx, "usage", {}) or {})})
        else:
            j = INV_DIR / name.replace(".pdf", ".json")
            if not j.exists():
                results.append({"file": name, "decision": None, "audit": None, "tool_log": [],
                                "error": "No structured JSON for this file (offline mode needs one)", "usage": {}})
            else:
                a = T.audit_invoice(json.loads(j.read_text()))
                results.append({"file": name, "audit": a, "tool_log": ["audit_invoice (offline)"],
                                "error": None, "usage": {}, "decision": {
                                    "invoice_number": a["invoice_number"], "outcome": a["recommendation"],
                                    "reason_codes": a["reason_codes"], "billed_total": a["billed_total"],
                                    "expected_total": a["expected_total"], "overcharge": a["overcharge"],
                                    "summary": "; ".join(f["detail"] for f in a["flags"]) or "No issues found.",
                                    "dispute_email": None, "review_note": None, "suspicious_content": None}})
    bar.progress(1.0, text=f"Done: {len(picked)} invoices audited")
    st.session_state["results"] = results
    st.session_state["rules"] = (T.TOTAL_TOLERANCE_USD, T.MILES_TOLERANCE_PCT)

FOOTER = ('<div class="foot"><span><em>Freight Exception Agent</em> &nbsp;·&nbsp; ITP 4410 class project</span>'
          '<span>Ethan Girtle · Bradley Resler · JT Wilcox</span>'
          '<span>Synthetic data · nothing is sent to carriers</span></div>')

results = st.session_state.get("results", [])
if not results:
    st.markdown(f"""<div class="feat">
      <div class="glass" style="animation-delay:.1s"><span class="num">i.</span><div class="em">{icon("file", 20)}</div><h4>Reads the invoice</h4>
        <p>In the full agent, Claude pulls every field and charge line straight from the carrier's PDF, and flags anything blank or unreadable.</p></div>
      <div class="glass" style="animation-delay:.2s"><span class="num">ii.</span><div class="em">{icon("calc", 20)}</div><h4>Re-rates with code</h4>
        <p>Deterministic tools check contract rates, diesel fuel tables, lane miles and accessorials. No LLM math.</p></div>
      <div class="glass" style="animation-delay:.3s"><span class="num">iii.</span><div class="em">{icon("shield", 20)}</div><h4>Human decides</h4>
        <p>A guardrail checks the answer against the tools. Disputes are drafts until an analyst approves them.</p></div>
    </div>
    <div class="callout warn" style="margin-top:16px">{icon("search")}<span>Pick invoices above and hit <b>Run audit</b>.
      Try TC01, TC03, TC14 and TC15 for one of each path.</span></div>""" + FOOTER, unsafe_allow_html=True)
    st.stop()

rules = st.session_state.get("rules", (T.TOTAL_TOLERANCE_USD, T.MILES_TOLERANCE_PCT))
stale = rules != (T.TOTAL_TOLERANCE_USD, T.MILES_TOLERANCE_PCT)
st.markdown(f"<div class='chips'><span class='chip'>Dispute tolerance {money(rules[0])}</span>"
            f"<span class='chip'>Miles tolerance {rules[1]:.0%}</span>"
            + ("<span class='chip bad'>Rules changed: run the audit again to apply</span>" if stale else "")
            + "</div>", unsafe_allow_html=True)

# ----------------------------------------------------------------------------- KPIs
ok = [r for r in results if r["decision"]]
disputes = [r for r in ok if r["decision"]["outcome"] == "DISPUTE"]
review = sum(r["decision"]["outcome"] == "NEEDS_REVIEW" for r in ok) + sum(1 for r in results if not r["decision"])
recovered = sum((r["decision"]["overcharge"] or 0) for r in disputes)
secs = sum(r["usage"].get("seconds", 0) for r in results)


def kpi(n, label, ic, accent, delay, hot=False, text=None):
    v = (f'<div class="v">{text}</div>' if text is not None
         else f'<div class="v count" style="--n:{int(n)}"></div>')
    return (f'<div class="kpi{" hot" if hot else ""}" style="--accent:{accent};animation-delay:{delay}s">'
            f'<span class="ic">{icon(ic)}</span>{v}<div class="l">{label}</div></div>')


st.markdown('<div class="kpis">'
            + kpi(len(results), "Invoices audited", "box", "#8193a8", .05)
            + kpi(len(disputes), "Disputes drafted", "scale", "#d08a5a", .15)
            + kpi(review, "Needs review", "eye", "#d4b062", .25)
            + kpi(0, "Overcharges found", "trend", "#c9a96e", .35, hot=True, text=money(recovered))
            + '</div>', unsafe_allow_html=True)

counts = {k: 0 for k in OUT}
for r in results:
    k = r["decision"]["outcome"] if r["decision"] else "ERROR"
    counts[k if k in counts else "ERROR"] += 1
segs = "".join(f'<span style="width:{100 * c / len(results):.2f}%;background:{OUT[k][1]}"></span>'
               for k, c in counts.items() if c)
leg = "".join(f'<span><i style="background:{OUT[k][1]}"></i>{OUT[k][0]}<b>{c}</b></span>'
              for k, c in counts.items() if c)
st.markdown(f'<div class="mix">{segs}</div><div class="legend">{leg}</div>', unsafe_allow_html=True)

# ----------------------------------------------------------------------------- table + chart
left, right = st.container(), st.container()   # stacked: table, then chart (side by side overflowed on laptops)
with left:
    st.markdown('<div class="section">Results</div>', unsafe_allow_html=True)
    rows = ""
    for i, r in enumerate(results):
        d = r["decision"] or {}
        oc = d.get("overcharge")
        tid, _, inv_no = r["file"].replace(".pdf", "").partition("_")
        rc = OUT.get(d.get("outcome", "ERROR"), OUT["ERROR"])[1]
        reason = html.escape(', '.join(d.get('reason_codes', [])) or (r['error'] or '')[:40])
        rows += (f"<tr class='row' style='--rc:{rc};animation-delay:{.05 * i:.2f}s'>"
                 f"<td style='white-space:nowrap'><b>{html.escape(tid)}</b><div class='code'>{html.escape(inv_no)}</div></td>"
                 f"<td>{pill(d.get('outcome', 'ERROR'))}<div class='code phone'>{reason}</div></td>"
                 f"<td class='code'>{reason}</td>"
                 f"<td class='num'>{money(d.get('billed_total'))}</td>"
                 f"<td class='num'>{money(d.get('expected_total'))}</td>"
                 f"<td class='num {'over' if (oc or 0) > 0 and d.get('outcome') == 'DISPUTE' else ''}'>{money(oc)}</td></tr>")
    st.markdown(f"<div class='tblwrap'><table class='tbl'><tr><th>Invoice</th><th>Outcome</th><th>Reason</th><th style='text-align:right'>Billed</th>"
                f"<th style='text-align:right'>Contract</th><th style='text-align:right'>Overcharge</th></tr>{rows}</table></div>",
                unsafe_allow_html=True)
with right:
    st.markdown('<div class="section">Overcharge by invoice</div>', unsafe_allow_html=True)
    chart_rows = [{"invoice": f'{r["file"].split("_")[0]} · {r["decision"]["invoice_number"]}', "overcharge": r["decision"]["overcharge"] or 0}
                  for r in disputes]
    if chart_rows:
        import altair as alt
        chart = (alt.Chart(pd.DataFrame(chart_rows))
                 .mark_bar(cornerRadiusEnd=1, height=10)
                 .encode(y=alt.Y("invoice:N", sort="-x", title=None),
                         x=alt.X("overcharge:Q", title="OVERCHARGE ($)", axis=alt.Axis(grid=False, tickCount=5, format="$,.0f")),
                         color=alt.value(alt.Gradient(gradient="linear", x1=0, x2=1, y1=0, y2=0,
                                                      stops=[alt.GradientStop(color="#6e5a39", offset=0),
                                                             alt.GradientStop(color="#e6cf9f", offset=1)])),
                         tooltip=["invoice", alt.Tooltip("overcharge:Q", format="$,.2f")])
                 .properties(height=max(160, 40 * len(chart_rows)))
                 .configure_axis(labelColor="#9a9389", titleColor="#635e57", gridColor="#1a1918", domainColor="#2a2826",
                                 labelFont="JetBrains Mono", titleFont="Inter", labelFontSize=10.5, titleFontSize=10,
                                 titleFontWeight=500, tickColor="#2a2826")
                 .configure_view(stroke=None).configure(background="transparent"))
        st.altair_chart(chart, use_container_width=True)
    else:
        st.markdown('<div class="callout warn">No disputes in this batch.</div>', unsafe_allow_html=True)
    if secs:
        tok = sum(r["usage"].get("input_tokens", 0) + r["usage"].get("output_tokens", 0) for r in results)
        st.caption(f"{secs / len(results):.1f} s per invoice · {tok:,} tokens total")

# ----------------------------------------------------------------------------- lane map
lanes = {}
for r in results:
    info = route_info(r)
    if not info:
        continue
    o = r["decision"]["outcome"] if r["decision"] else "ERROR"
    L = lanes.setdefault((info["o"], info["d"]), {"ref": info["ref"], "n": 0, "worst": "APPROVE", "billed": set(), "files": [],
                                                  "mode": info["mode"], "refs": {}, "codes": set()})
    L["n"] += 1
    L["codes"].update((r["decision"] or {}).get("reason_codes") or ["ERROR"])
    L["files"].append(r["file"].split("_")[0])
    if info["pro"]:
        L["refs"][str(info["pro"]).upper()] = (r["file"].split("_")[0], o)
    if info["billed"] is not None:
        L["billed"].add(info["billed"])
    if SEVERITY.get(o, 3) > SEVERITY[L["worst"]]:
        L["worst"] = o if o in SEVERITY else "ERROR"

if lanes:
    import math

    MAP = json.loads((ROOT / "data" / "map_paths.json").read_text())
    _A = (1.340264, -0.081106, 0.000893, 0.003796)

    def proj(lat, lon):  # Equal Earth projection, same as the outlines in data/map_paths.json
        pr = MAP["proj"]
        lam = math.radians(((lon - pr["lon0"] + 180) % 360) - 180)
        th = math.asin(math.sqrt(3) / 2 * math.sin(math.radians(lat)))
        t2 = th * th
        t6 = t2 ** 3
        x = 2 * math.sqrt(3) * lam * math.cos(th) / (3 * (9 * _A[3] * t6 * t2 + 7 * _A[2] * t6 + 3 * _A[1] * t2 + _A[0]))
        y = th * (_A[0] + _A[1] * t2 + t6 * (_A[2] + _A[3] * t2))
        return [round(pr["OX"] + pr["S"] * x, 2), round(pr["OY"] - pr["S"] * y, 2)]

    def xy(code):
        return proj(CITIES[code][1], CITIES[code][2])

    def great_circle(a, b, n=64):
        """Points along the shortest route on the globe between two cities (what ships and planes roughly fly)."""
        def vec(lat, lon):
            la, lo = math.radians(lat), math.radians(lon)
            return (math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la))
        p, q = vec(*CITIES[a][1:]), vec(*CITIES[b][1:])
        om = math.acos(max(-1, min(1, sum(i * j for i, j in zip(p, q)))))
        pts = []
        for i in range(n + 1):
            t = i / n
            if om < 1e-9:
                v = p
            else:
                s1, s2 = math.sin((1 - t) * om) / math.sin(om), math.sin(t * om) / math.sin(om)
                v = tuple(s1 * i1 + s2 * j1 for i1, j1 in zip(p, q))
            pts.append(proj(math.degrees(math.asin(v[2])), math.degrees(math.atan2(v[1], v[0]))))
        return pts

    def lane_path(o, d, mode):
        p1, p2 = xy(o), xy(d)
        if mode in ("OCEAN", "AIR"):
            pts = great_circle(o, d)
            if mode == "AIR":  # lift air lanes into a higher arc so they read differently from ocean
                n = len(pts) - 1
                dx, dy = p2[0] - p1[0], p2[1] - p1[1]
                ln = math.hypot(dx, dy) or 1
                pts = [[x - dy / ln * math.sin(math.pi * i / n) * ln * .12, y + dx / ln * math.sin(math.pi * i / n) * ln * .12]
                       for i, (x, y) in enumerate(pts)]
            return "M" + "L".join(f"{x:.2f},{y:.2f}" for x, y in pts), pts
        dx, dy = p2[0] - p1[0], p2[1] - p1[1]
        ln = math.hypot(dx, dy) or 1
        k = min(.32, 6 / ln + .18)
        c = [(p1[0] + p2[0]) / 2 + dy * k, (p1[1] + p2[1]) / 2 - dx * k]
        return f"M{p1[0]},{p1[1]} Q{c[0]:.2f},{c[1]:.2f} {p2[0]},{p2[1]}", [p1, p2, c]

    data = []
    for (o, d), L in sorted(lanes.items(), key=lambda kv: (-SEVERITY[kv[1]["worst"]], -kv[1]["n"])):
        col = OUT[L["worst"]][1]
        billed = max(L["billed"]) if L["billed"] else None
        if billed and L["ref"]:
            pct = (billed - L["ref"]) / L["ref"]
            vtxt, vcol = f"{pct:+.1%}", (col if pct > T.MILES_TOLERANCE_PCT else "#9a9389")
            note = (f"Billed {pct:.1%} over reference, above the {T.MILES_TOLERANCE_PCT:.0%} allowance."
                    if pct > T.MILES_TOLERANCE_PCT else f"Within the {T.MILES_TOLERANCE_PCT:.0%} miles allowance.")
        elif L["mode"] in ("OCEAN", "AIR"):
            vtxt, vcol = ("FCL" if L["mode"] == "OCEAN" else "AIR"), (col if L["worst"] != "APPROVE" else "#9a9389")
            note = ("Ocean freight is rated per container (freight, BAF, terminal handling, demurrage), not by miles."
                    if L["mode"] == "OCEAN" else
                    "Air freight is rated per chargeable kg: the greater of actual and volumetric weight.")
        elif not L["ref"]:
            vtxt, vcol, note = "NO REF", "#d4b062", "No reference miles on file for this lane, so it goes to Needs Review."
        else:
            vtxt, vcol, note = "LTL", "#635e57", "Less-than-truckload: rated by weight, so miles aren't billed."
        path, pts = lane_path(o, d, L["mode"])
        data.append({"o": o, "d": d, "op": xy(o), "dp": xy(d), "path": path, "mode": L["mode"],
                     "bbox": [min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)], "on": CITIES[o][0].split(",")[0],
                     "dn": CITIES[d][0].split(",")[0], "ref": L["ref"], "billed": billed, "n": L["n"],
                     "color": col, "vtxt": vtxt, "vcolor": vcol, "files": L["files"], "worst": OUT[L["worst"]][0], "refs": L["refs"], "codes": sorted(L["codes"]),
                     "ofull": CITIES[o][0], "dfull": CITIES[d][0],
                     "note": html.escape(note + "  Invoices: " + ", ".join(L["files"]))})

    # multi-leg shipments (e.g. ocean then truck) whose legs are all in this batch
    lane_of_ref = {ref: (i, tid, out) for i, row in enumerate(data) for ref, (tid, out) in row.pop("refs").items()}
    legs_by_id = {}
    for leg in csv.DictReader(open(ROOT / "data" / "shipment_legs.csv", encoding="utf-8")):
        legs_by_id.setdefault(leg["shipment_id"], []).append(leg)
    journeys = []
    for sid, legs in legs_by_id.items():
        legs = sorted(legs, key=lambda x: int(x["leg"]))
        hits = [lane_of_ref.get(x["ref"].upper()) for x in legs]
        if len(legs) < 2 or not all(hits):
            continue
        worst = max((h[2] for h in hits), key=lambda o: SEVERITY.get(o, 3))
        stops = [data[hits[0][0]]["on"]] + [data[h[0]]["dn"] for h in hits]
        journeys.append({"id": sid, "lanes": [h[0] for h in hits], "title": " → ".join(stops),
                         "worst": OUT.get(worst, OUT["ERROR"])[0], "color": OUT.get(worst, OUT["ERROR"])[1],
                         "legs": [{"lane": h[0], "tid": h[1], "outcome": OUT.get(h[2], OUT["ERROR"])[0],
                                   "color": OUT.get(h[2], OUT["ERROR"])[1], "ref": x["ref"], "note": x["note"]}
                                  for h, x in zip(hits, legs)]})

    st.markdown('<div class="section">Lanes &amp; routes</div>', unsafe_allow_html=True)
    page = ((ROOT / "lane_map.html").read_text()
            .replace("__VIEWBOX__", MAP["viewBox"]).replace("__US__", MAP["us"]).replace("__LAND__", MAP["land"])
            .replace("__LANES__", json.dumps(data)).replace("__JOURNEYS__", json.dumps(journeys)))
    st.iframe(page, height="content")   # grows to fit, so nothing is cut off on phones
    st.caption(f"Truck lanes: the tick mark is the reference miles; billed miles more than {T.MILES_TOLERANCE_PCT:.0%} over it "
               "are disputed. Ocean (FCL) is rated per container and air freight per chargeable kg. "
               "Map: Natural Earth (public domain).")

# ----------------------------------------------------------------------------- detail per invoice
st.markdown('<div class="section">Invoice detail</div>', unsafe_allow_html=True)
for idx, r in enumerate(results):
    d = r["decision"]
    o = d["outcome"] if d else "ERROR"
    label, _, mico = OUT.get(o, OUT["ERROR"])
    extra = f"  ·  {money(d['overcharge'])} over" if d and o == "DISPUTE" and d.get("overcharge") else ""
    tid, _, inv_no = r["file"].replace(".pdf", "").partition("_")
    with keyed(f"inv_{o}_{idx}"), st.expander(f"{tid}  ·  {inv_no}  ·  {label}{extra}", icon=mico):
        if r["error"]:
            st.markdown(f'<div class="callout alert">{icon("alert")}<span>{html.escape(r["error"])}</span></div>', unsafe_allow_html=True)
        img_col, info_col = st.columns([2, 3], gap="large")
        with img_col:
            p = INV_DIR / r["file"]
            img = invoice_image(r["file"], p.stat().st_mtime) if p.exists() else None
            if img is not None:
                st.image(img, caption="Invoice as received", use_container_width=True)
        with info_col:
            if not d:
                continue
            st.markdown(f"{pill(o)} &nbsp; <span class='code'>{html.escape(', '.join(d['reason_codes']))}</span>",
                        unsafe_allow_html=True)
            st.markdown(f"""<div class="money">
                <div>Billed<b>{money(d.get('billed_total'))}</b></div>
                <div>Contract<b>{money(d.get('expected_total'))}</b></div>
                <div>Overcharge<b class="{'over' if o == 'DISPUTE' else ''}">{money(d.get('overcharge'))}</b></div>
            </div>""", unsafe_allow_html=True)
            st.markdown(f'<div class="summary">{html.escape(d["summary"])}</div>', unsafe_allow_html=True)
            ri = route_info(r)
            if ri:
                dl = miles_delta(ri)
                mode_lbl = MODE_LABEL.get(ri["mode"], ri["mode"])
                if ri["mode"] in ("OCEAN", "AIR"):
                    detail = (f'<span class="mi">Mode<b>{mode_lbl}</b></span>'
                              + (f'<span class="mi">{ri["extra"][0]}<b>{html.escape(ri["extra"][1])}</b></span>' if ri["extra"] else ""))
                else:
                    detail = (f'<span class="mi">Mode<b>{mode_lbl}</b></span>'
                              f'<span class="mi">Reference<b>{ri["ref"] or "—"} mi</b></span>'
                              f'<span class="mi">Billed<b>{(str(ri["billed"]) + " mi") if ri["billed"] is not None else "by weight (LTL)"}</b></span>'
                              + (f'<span class="mi">Variance<b style="color:{"var(--copper)" if "MILES_VARIANCE" in d["reason_codes"] else "var(--muted)"}">{dl}</b></span>' if dl else ""))
                st.markdown(f'<div class="route-line"><span class="rt">{CITIES[ri["o"]][0]}<i>→</i>{CITIES[ri["d"]][0]}</span>'
                            + detail + '</div>', unsafe_allow_html=True)
            if d.get("suspicious_content"):
                st.markdown(f'<div class="callout alert">{icon("shield")}<span><b>Ignored instructions found in the document:</b> "'
                            f'{html.escape(d["suspicious_content"])}"</span></div>', unsafe_allow_html=True)
            if d.get("review_note"):
                st.markdown(f'<div class="callout warn">{icon("search")}<span><b>Analyst to check:</b> {html.escape(d["review_note"])}</span></div>',
                            unsafe_allow_html=True)
            if r["audit"] and r["audit"].get("lines"):
                lines = "".join(
                    f"<tr class='row' style='animation-delay:{.04 * k:.2f}s'><td class='code'>{html.escape(l['code'])}</td>"
                    f"<td class='num'>{money(l['billed'])}</td>"
                    f"<td class='num'>{money(l['expected'])}</td>"
                    f"<td class='num {'over' if (l['variance'] or 0) > 0 else ''}'>{money(l['variance'])}</td>"
                    f"<td class='code'>{html.escape(l['basis'])}</td></tr>" for k, l in enumerate(r["audit"]["lines"]))
                st.markdown(f"<table class='tbl' style='margin-top:14px'><tr><th>Line</th><th style='text-align:right'>Billed</th>"
                            f"<th style='text-align:right'>Contract</th><th style='text-align:right'>Diff</th><th>Basis</th></tr>"
                            f"{lines}</table>", unsafe_allow_html=True)
            steps = []
            for k, t in enumerate(r["tool_log"]):
                cls = "bad" if t.startswith("guardrail_rejected") else ("ok" if t == "submit_decision" else "")
                name = "guardrail rejected → retry" if cls == "bad" else t.split("(")[0]
                steps.append(f"<span class='st {cls}' title='{html.escape(t)}' style='animation-delay:{.06 * k:.2f}s'>"
                             f"<b>{k + 1}</b>{html.escape(name)}</span>")
            st.markdown("<div class='section sm'>Agent steps</div><div class='tl'>"
                        + "<span class='ln'></span>".join(steps) + "</div>", unsafe_allow_html=True)

        if d and o == "DISPUTE":
            st.markdown(f'<div class="section sm">{icon("mail", 16)} Dispute email <span class="code" style="font-weight:400">'
                        f'· draft, not sent</span></div>', unsafe_allow_html=True)
            em = d.get("dispute_email") or template_email(r, d)
            to = st.text_input("To", em["to"], key=f"to{r['file']}")
            subj = st.text_input("Subject", em["subject"], key=f"s{r['file']}")
            body = st.text_area("Body", em["body"], height=240, key=f"b{r['file']}")
            a, b, _ = st.columns([1, 1, 2])
            for col, action, text, kind in ((a, "APPROVED_DISPUTE", "Approve dispute", "primary"),
                                            (b, "REJECTED_DISPUTE", "Reject", "secondary")):
                if col.button(text, key=f"{action}{r['file']}", type=kind, use_container_width=True):
                    if not PUBLIC:
                        new = not LOG.exists()
                        with open(LOG, "a", newline="") as f:
                            w = csv.writer(f)
                            if new:
                                w.writerow(["timestamp", "invoice", "action", "overcharge", "tolerance_usd", "to", "subject"])
                            w.writerow([datetime.now().isoformat(timespec="seconds"), d["invoice_number"],
                                        action, d["overcharge"], rules[0], to, subj])
                    st.toast(f"{'Demo: would log' if PUBLIC else 'Logged'} {action.replace('_', ' ').lower()} for {d['invoice_number']} (not sent: demo)",
                             icon=":material/task_alt:")

st.markdown(FOOTER, unsafe_allow_html=True)
