"""Deterministic audit tools for the Freight Exception Agent.

Design rule: the LLM never does arithmetic or sets dollar amounts.
Every number in an audit result comes from these functions.
"""
from __future__ import annotations

import csv
import json
import os
from datetime import date, datetime, timedelta
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"

# ---- tolerances / business rules (documented in the architecture brief) ----
# Defaults can be overridden with env vars or changed at runtime (the app's sidebar sets them per session).
TOTAL_TOLERANCE_USD = float(os.getenv("TOTAL_TOLERANCE_USD", "5.00"))  # total overcharge at or below this is approved
MILES_TOLERANCE_PCT = float(os.getenv("MILES_TOLERANCE_PCT", "0.02"))  # billed miles may exceed reference miles by 2%
TL_FSC_PEG = 1.25               # TL fuel surcharge peg ($/gal)
TL_FSC_MPG = 6.0                # TL fuel surcharge MPG divisor

LOCATIONS = {
    "KAL": "Kalamazoo, MI", "CHI": "Chicago, IL", "MEM": "Memphis, TN",
    "DAL": "Dallas, TX", "LAX": "Los Angeles, CA", "PHX": "Phoenix, AZ",
    "POR": "Portage, MI", "ATL": "Atlanta, GA", "FLL": "Fort Lauderdale, FL",
    "CLT": "Charlotte, NC",
    # international ports / airports (ocean and air contracts)
    "SHA": "Shanghai, CN", "LGB": "Long Beach, CA", "RTM": "Rotterdam, NL", "SAV": "Savannah, GA",
    "ORK": "Cork, IE", "SZX": "Shenzhen, CN", "FRA": "Frankfurt, DE",
}
AIR_ROUND_KG = 0.5               # air chargeable weight is rounded up to the next 0.5 kg
WEIGHT_BREAKS = [(500, "rate_500"), (300, "rate_300"), (100, "rate_100"), (45, "rate_45"), (0, "rate_n")]
_CITY_TO_CODE = {v.lower(): k for k, v in LOCATIONS.items()}
_CITY_TO_CODE.update({v.split(",")[0].lower(): k for k, v in LOCATIONS.items()})


def _read(name: str) -> list[dict]:
    with open(DATA / name, newline="") as f:
        return list(csv.DictReader(f))


def _loc(x: str) -> str:
    x = (x or "").strip()
    if x.upper() in LOCATIONS:
        return x.upper()
    code = _CITY_TO_CODE.get(x.lower()) or _CITY_TO_CODE.get(x.split(",")[0].strip().lower())
    if not code:
        raise ValueError(f"Unknown location: {x!r}")
    return code


def _r(x: float) -> float:
    return round(x + 1e-9, 2)


# --------------------------------------------------------------------------
# Look-up tools
# --------------------------------------------------------------------------
def lookup_shipment(pro_number: str) -> dict:
    """Find the shipment / bill of lading record for a carrier PRO number."""
    for row in _read("shipments.csv"):
        if row["pro_number"].strip().upper() == pro_number.strip().upper():
            row = dict(row)
            row["weight_lbs"] = int(row["weight_lbs"])
            row["detention_hours"] = float(row["detention_hours"] or 0)
            row["accessorials_performed"] = [a for a in row["accessorials_performed"].split("|") if a]
            return {"found": True, "mode": "TRUCK", **row}
    for row in _read("intl_shipments.csv"):   # ocean bill of lading / air waybill numbers
        if row["ref"].strip().upper() == pro_number.strip().upper():
            row = {k: v for k, v in row.items() if v != ""}
            for k in ("containers", "terminal_days", "pieces"):
                if k in row:
                    row[k] = int(row[k])
            for k in ("actual_kg", "length_cm", "width_cm", "height_cm"):
                if k in row:
                    row[k] = float(row[k])
            row["pro_number"] = row.pop("ref")
            return {"found": True, "accessorials_performed": [], **row}
    return {"found": False, "pro_number": pro_number}


def lookup_contract(carrier_scac: str, origin: str, destination: str) -> dict:
    """Return the contracted lane rate and the carrier's approved accessorial schedule."""
    o, d = _loc(origin), _loc(destination)
    lane = next((r for r in _read("contract_rates.csv")
                 if r["scac"] == carrier_scac.upper() and r["origin"] == o and r["destination"] == d), None)
    acc = {r["code"]: {"description": r["description"], "rate": float(r["rate"]),
                       "unit": r["unit"], "free_units": float(r["free_units"] or 0)}
           for r in _read("accessorial_schedule.csv") if r["scac"] == carrier_scac.upper()}
    if not lane:
        intl = _intl_contract(carrier_scac.upper(), o, d)
        if intl:
            return intl
        return {"found": False, "scac": carrier_scac, "origin": o, "destination": d,
                "approved_accessorials": acc}
    return {"found": True, "scac": lane["scac"], "carrier": lane["carrier"], "mode": lane["mode"],
            "origin": o, "destination": d, "rate": float(lane["rate"]),
            "rate_unit": lane["rate_unit"], "min_charge": float(lane["min_charge"]),
            "approved_accessorials": acc}


OCEAN_CODES = {"OCEAN_FREIGHT": "Ocean freight, per container", "BAF": "Bunker (fuel) adjustment, per container",
               "THC_ORIGIN": "Origin terminal handling, per container",
               "THC_DEST": "Destination terminal handling, per container",
               "DOC_FEE": "Bill of lading / documentation fee, per B/L",
               "DEMURRAGE": "Demurrage, per container per day past free time"}
AIR_CODES = {"AIR_FREIGHT": "Air freight, per chargeable kg (weight-break rate, minimum applies)",
             "FUEL": "Fuel surcharge, per chargeable kg", "SECURITY": "Security surcharge, per chargeable kg"}


def _intl_contract(scac: str, o: str, d: str) -> dict | None:
    """Ocean or air contract for a port/airport pair, in the same shape the agent already reads."""
    rows = [r for r in _read("ocean_rates.csv") if r["scac"] == scac and r["origin"] == o and r["destination"] == d]
    if rows:
        f = lambda r, k: float(r[k])
        return {"found": True, "scac": scac, "carrier": rows[0]["carrier"], "mode": "OCEAN", "origin": o,
                "destination": d, "rate_unit": "per container",
                "containers": {r["container"]: {k: f(r, k) for k in ("rate", "baf", "origin_thc", "dest_thc",
                                                                    "demurrage_per_day")} for r in rows},
                "doc_fee": float(rows[0]["doc_fee"]), "free_days": int(rows[0]["free_days"]),
                "charge_codes": OCEAN_CODES, "approved_accessorials": {}}
    for r in _read("air_rates.csv"):
        if r["scac"] == scac and r["origin"] == o and r["destination"] == d:
            return {"found": True, "scac": scac, "carrier": r["carrier"], "mode": "AIR", "origin": o,
                    "destination": d, "rate_unit": "per chargeable kg", "min_charge": float(r["min_charge"]),
                    "weight_breaks_usd_per_kg": {k: float(r[k]) for _, k in WEIGHT_BREAKS},
                    "fuel_per_kg": float(r["fuel_per_kg"]), "security_per_kg": float(r["security_per_kg"]),
                    "dim_divisor": int(r["dim_divisor"]), "charge_codes": AIR_CODES, "approved_accessorials": {}}
    return None


def calc_chargeable_weight(pieces: int, length_cm: float, width_cm: float, height_cm: float,
                           actual_kg: float, dim_divisor: int = 6000) -> dict:
    """Air chargeable weight: the greater of actual and volumetric weight, rounded up to the next 0.5 kg."""
    import math
    vol = pieces * length_cm * width_cm * height_cm / dim_divisor
    kg = max(actual_kg, vol)
    kg = math.ceil(kg / AIR_ROUND_KG - 1e-9) * AIR_ROUND_KG
    return {"actual_kg": actual_kg, "volumetric_kg": round(vol, 2), "chargeable_kg": kg,
            "basis": f"max(actual {actual_kg:g} kg, volumetric {pieces} x {length_cm:g}x{width_cm:g}x{height_cm:g} cm "
                     f"/ {dim_divisor} = {vol:.1f} kg)"}


def get_lane_miles(origin: str, destination: str) -> dict:
    """Reference (contract) miles for a lane."""
    o, d = _loc(origin), _loc(destination)
    for r in _read("lane_miles.csv"):
        if {r["origin"], r["destination"]} == {o, d}:
            return {"found": True, "origin": o, "destination": d, "miles": int(r["miles"])}
    return {"found": False, "origin": o, "destination": d}


def get_diesel_price(ship_date: str) -> dict:
    """Weekly national diesel price in effect on the ship date.

    Rule: use the price published for the Monday on or before the ship date.
    Source: data/diesel_index.csv (synthetic). If EIA_API_KEY is set and
    USE_LIVE_EIA=1, pulls the real EIA weekly on-highway diesel series instead.
    """
    d = datetime.strptime(ship_date, "%Y-%m-%d").date()
    week = d - timedelta(days=d.weekday())
    if os.getenv("USE_LIVE_EIA") == "1" and os.getenv("EIA_API_KEY"):
        return _eia_live(week)
    rows = {r["week_of"]: float(r["usd_per_gal"]) for r in _read("diesel_index.csv")}
    if week.isoformat() not in rows:
        return {"found": False, "ship_date": ship_date, "week_of": week.isoformat()}
    return {"found": True, "ship_date": ship_date, "week_of": week.isoformat(),
            "usd_per_gal": rows[week.isoformat()], "source": "synthetic diesel_index.csv"}


def _eia_live(week: date) -> dict:  # pragma: no cover - needs network + key
    import urllib.request
    url = ("https://api.eia.gov/v2/petroleum/pri/gnd/data/?frequency=weekly&data[0]=value"
           "&facets[series][]=EMD_EPD2D_PTE_NUS_DPG"
           f"&start={(week - timedelta(days=6)).isoformat()}&end={(week + timedelta(days=6)).isoformat()}"
           f"&api_key={os.environ['EIA_API_KEY']}")
    data = json.load(urllib.request.urlopen(url, timeout=15))["response"]["data"]
    if not data:
        return {"found": False, "week_of": week.isoformat(), "source": "EIA API"}
    best = min(data, key=lambda r: abs((datetime.strptime(r["period"], "%Y-%m-%d").date() - week).days))
    return {"found": True, "week_of": best["period"], "usd_per_gal": float(best["value"]),
            "source": "EIA API (live)"}


def check_duplicate(pro_number: str, invoice_number: str) -> dict:
    """Check the paid-invoice ledger for a prior payment on the same PRO."""
    hits = [r for r in _read("paid_invoices.csv")
            if r["pro_number"].upper() == pro_number.upper() and r["invoice_number"] != invoice_number]
    return {"duplicate": bool(hits), "prior_payments": hits}


# --------------------------------------------------------------------------
# Calculation tools
# --------------------------------------------------------------------------
def calc_fuel_surcharge(mode: str, diesel_usd_per_gal: float, miles: float = 0,
                        linehaul_usd: float = 0) -> dict:
    """Contract fuel surcharge. TL: $/mile formula. LTL: % of linehaul from bracket table."""
    if mode == "TL":
        per_mile = max(0.0, round((diesel_usd_per_gal - TL_FSC_PEG) / TL_FSC_MPG, 3))
        return {"method": f"TL: (diesel - {TL_FSC_PEG}) / {TL_FSC_MPG} per mile",
                "rate_per_mile": per_mile, "amount": _r(per_mile * miles)}
    for r in _read("ltl_fuel_table.csv"):
        if float(r["min_price"]) <= diesel_usd_per_gal < float(r["max_price"]):
            pct = float(r["pct"])
            return {"method": "LTL: % of linehaul from fuel table", "pct": pct,
                    "amount": _r(linehaul_usd * pct / 100)}
    raise ValueError(f"Diesel price {diesel_usd_per_gal} outside LTL fuel table")


REQUIRED_FIELDS = ["invoice_number", "scac", "pro_number", "ship_date", "origin", "destination", "total"]


def _blank(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def find_missing_fields(invoice: dict) -> list[str]:
    """Required invoice fields that are blank. Mode-specific fields are checked after the contract lookup."""
    missing = [f for f in REQUIRED_FIELDS if _blank(invoice.get(f))]
    items = invoice.get("line_items") or []
    if not items:
        missing.append("line_items")
    for li in items:
        if _blank(li.get("amount")):
            missing.append(f"amount for '{li.get('description') or li.get('code')}'")
    return missing


def verify_against_text(invoice: dict, text: str) -> list[str]:
    """Values the LLM extracted that do not appear in the document text (possible guesses)."""
    t = text.replace(" ", "")
    bad = []
    for f in ("invoice_number", "pro_number"):
        v = invoice.get(f)
        if not _blank(v) and str(v).replace(" ", "") not in t:
            bad.append(f"{f}={v}")
    money = [("total", invoice.get("total"))] + [(f"amount for '{li.get('description')}'", li.get("amount"))
                                                 for li in invoice.get("line_items") or []]
    for name, v in money:
        if v is not None and f"{float(v):,.2f}" not in t:
            bad.append(f"{name}={v}")
    for f in ("billed_miles", "billed_weight_lbs", "containers", "chargeable_weight_kg"):
        v = invoice.get(f)
        if v is not None and f"{int(v):,}" not in t and str(int(v)) not in t:
            bad.append(f"{f}={v}")
    return bad


def audit_invoice(invoice: dict, source_text: str | None = None) -> dict:
    """Full re-rate of one structured invoice against contract, BOL, fuel index and miles.

    `invoice` keys: invoice_number, scac, pro_number, ship_date, origin, destination,
    billed_miles (TL, optional), billed_weight_lbs (LTL, optional),
    line_items: [{code, description, quantity, amount}], total.
    Returns line-by-line expected vs billed, flags, and a recommended outcome.
    """
    flags: list[dict] = []
    lines: list[dict] = []

    def flag(code, detail, severity):
        flags.append({"code": code, "detail": detail, "severity": severity})

    # ---- data completeness and extraction checks run before any math ----
    missing = find_missing_fields(invoice)
    if missing:
        flag("MISSING_DATA", "Missing on invoice: " + ", ".join(missing), "review")
        return _result(invoice, lines, flags, None, None)
    if source_text is not None:
        unverified = verify_against_text(invoice, source_text)
        if unverified:
            flag("VALUE_NOT_IN_DOCUMENT", "Extracted values not found in the invoice text: " +
                 ", ".join(unverified), "review")
            return _result(invoice, lines, flags, None, None)

    inv_no, pro = invoice.get("invoice_number"), invoice.get("pro_number")
    billed_items = invoice.get("line_items") or []
    billed_total = _r(sum(float(li["amount"]) for li in billed_items))
    if invoice.get("total") is not None and abs(billed_total - float(invoice["total"])) > 0.01:
        flag("TOTAL_MISMATCH", f"Line items sum to ${billed_total:,.2f} but invoice total is "
             f"${float(invoice['total']):,.2f}", "review")

    dup = check_duplicate(pro, inv_no)
    if dup["duplicate"]:
        p = dup["prior_payments"][0]
        ref_name = {"OCEAN": "B/L", "AIR": "AWB"}.get(lookup_shipment(pro).get("mode"), "PRO")
        flag("DUPLICATE", f"{ref_name} {pro} already paid on invoice {p['invoice_number']} "
             f"(${float(p['amount']):,.2f} on {p['paid_date']}); entire invoice is a duplicate", "dispute")
        return _result(invoice, lines, flags, billed_total, 0.0)

    shp = lookup_shipment(pro)
    if not shp["found"]:
        flag("NO_SHIPMENT_MATCH", f"No shipment/BOL found for PRO {pro}", "review")
        return _result(invoice, lines, flags, billed_total, None)
    if shp["scac"] != invoice["scac"].upper():
        flag("CARRIER_MISMATCH", f"PRO {pro} was tendered to {shp['scac']}, invoice is from "
             f"{invoice['scac']}", "review")
        return _result(invoice, lines, flags, billed_total, None)

    k = lookup_contract(invoice["scac"], shp["origin"], shp["destination"])
    if not k["found"]:
        flag("NO_CONTRACT_RATE", f"No contracted rate for {invoice['scac']} "
             f"{shp['origin']}->{shp['destination']} (missing reference data or off-contract lane)", "review")
        return _result(invoice, lines, flags, billed_total, None)

    if k["mode"] in ("OCEAN", "AIR"):
        return _audit_intl(invoice, shp, k, billed_total, billed_items, flags, lines, flag)

    fuel = get_diesel_price(shp["ship_date"])
    if not fuel["found"]:
        flag("MISSING_REFERENCE_DATA", f"No diesel price on file for the week of {fuel['week_of']}", "review")
        return _result(invoice, lines, flags, billed_total, None)

    # ---- linehaul ----
    if k["mode"] == "TL" and invoice.get("billed_miles") is None:
        flag("MISSING_DATA", "Missing on invoice: billed miles (required for truckload)", "review")
        return _result(invoice, lines, flags, billed_total, None)
    if k["mode"] == "LTL" and invoice.get("billed_weight_lbs") is None:
        flag("MISSING_DATA", "Missing on invoice: billed weight (required for LTL)", "review")
        return _result(invoice, lines, flags, billed_total, None)

    if k["mode"] == "TL":
        ref = get_lane_miles(shp["origin"], shp["destination"])
        if not ref["found"]:
            flag("MISSING_REFERENCE_DATA", f"No reference miles on file for {shp['origin']}->"
                 f"{shp['destination']}; add the lane to the mileage table before auditing", "review")
            return _result(invoice, lines, flags, billed_total, None)
        miles = ref["miles"]
        bm = invoice.get("billed_miles")
        if bm and bm > miles * (1 + MILES_TOLERANCE_PCT):
            flag("MILES_VARIANCE", f"Billed {bm} miles vs {miles} reference miles "
                 f"(over the {MILES_TOLERANCE_PCT:.0%} allowance)", "dispute")
        linehaul = _r(max(k["min_charge"], miles * k["rate"]))
        basis = f"{miles} mi x ${k['rate']:.2f}/mi (min ${k['min_charge']:,.2f})"
        fsc = calc_fuel_surcharge("TL", fuel["usd_per_gal"], miles=miles)
    else:
        wt = shp["weight_lbs"]
        bw = invoice.get("billed_weight_lbs")
        if bw and bw > wt:
            flag("WEIGHT_VARIANCE", f"Billed weight {bw} lbs vs BOL weight {wt} lbs. Carrier may have "
                 "reweighed; request the inspection/reweigh certificate", "review")
        linehaul = _r(max(k["min_charge"], wt / 100 * k["rate"]))
        basis = f"{wt} lbs / 100 x ${k['rate']:.2f}/cwt (min ${k['min_charge']:,.2f})"
        fsc = calc_fuel_surcharge("LTL", fuel["usd_per_gal"], linehaul_usd=linehaul)

    expected = {"LINEHAUL": (linehaul, basis),
                "FUEL": (fsc["amount"], f"{fsc['method']}; diesel ${fuel['usd_per_gal']:.3f} "
                                         f"week of {fuel['week_of']}")}

    # ---- accessorials ----
    for li in billed_items:
        code = li["code"].upper()
        if code in ("LINEHAUL", "FUEL"):
            continue
        sched = k["approved_accessorials"].get(code)
        if not sched:
            flag("UNCONTRACTED_CHARGE", f"'{li.get('description', code)}' (${float(li['amount']):,.2f}) "
                 "is not in the carrier's accessorial schedule; may need a spot quote or approval",
                 "review")
            expected[code] = (None, "not in contract")
            continue
        if code not in shp["accessorials_performed"]:
            flag("UNSUPPORTED_ACCESSORIAL", f"{sched['description']} billed but not recorded on BOL",
                 "dispute")
            expected[code] = (0.0, "not on BOL")
            continue
        if sched["unit"] == "hour":
            hrs = max(0.0, shp["detention_hours"] - sched["free_units"])
            expected[code] = (_r(hrs * sched["rate"]),
                              f"{shp['detention_hours']} hrs on site - {sched['free_units']:.0f} free "
                              f"= {hrs} hrs x ${sched['rate']:.2f}")
        else:
            expected[code] = (_r(sched["rate"]), f"flat ${sched['rate']:.2f}")

    # ---- compare line by line ----
    billed_by_code: dict[str, float] = {}
    for li in billed_items:
        billed_by_code[li["code"].upper()] = billed_by_code.get(li["code"].upper(), 0) + float(li["amount"])
    for code, (exp, why) in expected.items():
        b = _r(billed_by_code.get(code, 0.0))
        lines.append({"code": code, "billed": b, "expected": exp, "basis": why,
                      "variance": None if exp is None else _r(b - exp)})

    for ln in lines:
        if ln["variance"] is None or ln["variance"] <= 0:
            continue
        explained = {"MILES_VARIANCE", "WEIGHT_VARIANCE"} & {f["code"] for f in flags}
        if ln["code"] in ("LINEHAUL", "FUEL") and explained:
            continue  # variance already explained by the miles/weight flag
        if ln["code"] == "LINEHAUL":
            flag("RATE_VARIANCE", f"Linehaul overbilled by ${ln['variance']:,.2f} ({ln['basis']})", "minor")
        elif ln["code"] == "FUEL":
            flag("FUEL_VARIANCE", f"Fuel surcharge overbilled by ${ln['variance']:,.2f}", "minor")
        elif ln["code"] not in ("LINEHAUL",) and ln["expected"] not in (None, 0.0):
            flag("ACCESSORIAL_VARIANCE", f"{ln['code']} overbilled by ${ln['variance']:,.2f} "
                 f"({ln['basis']})", "minor")

    exp_total = _r(sum(ln["expected"] for ln in lines if ln["expected"] is not None))
    return _result(invoice, lines, flags, billed_total, exp_total)


def _audit_intl(invoice, shp, k, billed_total, billed_items, flags, lines, flag) -> dict:
    """Re-rate an ocean or air invoice against its rate sheet and the booking record."""
    expected: dict[str, tuple] = {}
    if k["mode"] == "OCEAN":
        if invoice.get("containers") is None or _blank(invoice.get("container_type")):
            flag("MISSING_DATA", "Missing on invoice: container count and/or container type (required for ocean)", "review")
            return _result(invoice, lines, flags, billed_total, None)
        ctype = shp["container_type"]
        if str(invoice["container_type"]).upper() != ctype:
            flag("EQUIPMENT_MISMATCH", f"Invoice bills {invoice['container_type']} containers but the booking is "
                 f"{ctype}; confirm equipment with the carrier", "review")
            return _result(invoice, lines, flags, billed_total, None)
        n = shp["containers"]
        if int(invoice["containers"]) > n:
            flag("CONTAINER_COUNT_VARIANCE", f"Billed {invoice['containers']} containers vs {n} on the bill of lading",
                 "dispute")
        c = k["containers"][ctype]
        expected["OCEAN_FREIGHT"] = (_r(n * c["rate"]), f"{n} x {ctype} x ${c['rate']:,.2f}")
        expected["BAF"] = (_r(n * c["baf"]), f"{n} x {ctype} BAF ${c['baf']:,.2f}")
        expected["THC_ORIGIN"] = (_r(n * c["origin_thc"]), f"{n} x origin THC ${c['origin_thc']:,.2f}")
        expected["THC_DEST"] = (_r(n * c["dest_thc"]), f"{n} x destination THC ${c['dest_thc']:,.2f}")
        expected["DOC_FEE"] = (_r(k["doc_fee"]), f"flat ${k['doc_fee']:,.2f} per B/L")
        days = max(0, shp.get("terminal_days", 0) - k["free_days"])
        dem_billed = any(li["code"].upper() == "DEMURRAGE" for li in billed_items)
        if dem_billed and days == 0:
            flag("UNSUPPORTED_ACCESSORIAL", f"Demurrage billed but containers left the terminal within "
                 f"{k['free_days']} free days ({shp.get('terminal_days', 0)} days on terminal)", "dispute")
            expected["DEMURRAGE"] = (0.0, "within free time")
        elif days:
            expected["DEMURRAGE"] = (_r(days * n * c["demurrage_per_day"]),
                                     f"({shp['terminal_days']} days on terminal - {k['free_days']} free) = {days} days "
                                     f"x {n} cntr x ${c['demurrage_per_day']:,.2f}")
        explained = {"CONTAINER_COUNT_VARIANCE"}
    else:  # AIR
        if invoice.get("chargeable_weight_kg") is None:
            flag("MISSING_DATA", "Missing on invoice: chargeable weight (required for air freight)", "review")
            return _result(invoice, lines, flags, billed_total, None)
        cw = calc_chargeable_weight(shp["pieces"], shp["length_cm"], shp["width_cm"], shp["height_cm"],
                                    shp["actual_kg"], k["dim_divisor"])
        kg = cw["chargeable_kg"]
        if float(invoice["chargeable_weight_kg"]) > kg + 1e-9:
            flag("CHARGEABLE_WEIGHT_VARIANCE", f"Billed {float(invoice['chargeable_weight_kg']):g} kg chargeable vs "
                 f"{kg:g} kg from the air waybill ({cw['basis']})", "dispute")
        brk = next(key for floor, key in WEIGHT_BREAKS if kg >= floor)
        rate = k["weight_breaks_usd_per_kg"][brk]
        expected["AIR_FREIGHT"] = (_r(max(k["min_charge"], kg * rate)),
                                   f"{kg:g} kg x ${rate:.2f}/kg ({brk.replace('rate_', '')} break; min ${k['min_charge']:,.2f}); {cw['basis']}")
        expected["FUEL"] = (_r(kg * k["fuel_per_kg"]), f"{kg:g} kg x ${k['fuel_per_kg']:.2f}/kg")
        expected["SECURITY"] = (_r(kg * k["security_per_kg"]), f"{kg:g} kg x ${k['security_per_kg']:.2f}/kg")
        explained = {"CHARGEABLE_WEIGHT_VARIANCE"}

    for li in billed_items:
        code = li["code"].upper()
        if code not in expected and code not in k["charge_codes"]:
            flag("UNCONTRACTED_CHARGE", f"'{li.get('description', code)}' (${float(li['amount']):,.2f}) is not on "
                 "the rate sheet; may need a spot quote or approval", "review")
            expected[code] = (None, "not in contract")
    billed_by_code: dict[str, float] = {}
    for li in billed_items:
        billed_by_code[li["code"].upper()] = billed_by_code.get(li["code"].upper(), 0) + float(li["amount"])
    for code, (exp, why) in expected.items():
        b = _r(billed_by_code.get(code, 0.0))
        lines.append({"code": code, "billed": b, "expected": exp, "basis": why,
                      "variance": None if exp is None else _r(b - exp)})
    base = "OCEAN_FREIGHT" if k["mode"] == "OCEAN" else "AIR_FREIGHT"
    fuel = "BAF" if k["mode"] == "OCEAN" else "FUEL"
    has_explained = explained & {f["code"] for f in flags}
    for ln in lines:
        if ln["variance"] is None or ln["variance"] <= 0 or ln["expected"] == 0.0 and ln["code"] == "DEMURRAGE":
            continue
        if has_explained and ln["code"] in (base, fuel, "SECURITY", "THC_ORIGIN", "THC_DEST"):
            continue  # already explained by the container-count / chargeable-weight flag
        if ln["code"] == base:
            flag("RATE_VARIANCE", f"{base.replace('_', ' ').title()} overbilled by ${ln['variance']:,.2f} ({ln['basis']})", "minor")
        elif ln["code"] == fuel:
            flag("FUEL_VARIANCE", f"{'BAF (bunker fuel)' if fuel == 'BAF' else 'Fuel surcharge'} overbilled by "
                 f"${ln['variance']:,.2f} ({ln['basis']})", "minor")
        elif ln["expected"] is not None:
            flag("ACCESSORIAL_VARIANCE", f"{ln['code']} overbilled by ${ln['variance']:,.2f} ({ln['basis']})", "minor")
    exp_total = _r(sum(ln["expected"] for ln in lines if ln["expected"] is not None))
    return _result(invoice, lines, flags, billed_total, exp_total)


def _result(invoice, lines, flags, billed_total, expected_total) -> dict:
    over = None if expected_total is None else _r(billed_total - expected_total)
    # escalate minor variances only when total overcharge exceeds tolerance
    for f in flags:
        if f["severity"] == "minor":
            f["severity"] = "dispute" if (over or 0) > TOTAL_TOLERANCE_USD else "info"
    sev = {f["severity"] for f in flags}
    if "review" in sev:
        rec = "NEEDS_REVIEW"
    elif "dispute" in sev:
        rec = "DISPUTE"
    else:
        rec = "APPROVE"
    return {
        "invoice_number": invoice.get("invoice_number"), "pro_number": invoice.get("pro_number"),
        "scac": invoice.get("scac"), "recommendation": rec,
        "reason_codes": [f["code"] for f in flags if f["severity"] != "info"] or
                        (["WITHIN_TOLERANCE"] if flags else ["CLEAN"]),
        "flags": flags, "lines": lines, "billed_total": billed_total,
        "expected_total": expected_total, "overcharge": over,
        "tolerance_usd": TOTAL_TOLERANCE_USD, "miles_tolerance_pct": MILES_TOLERANCE_PCT,
    }


def extract_pdf_text(path: str) -> str:
    """Raw text of an invoice PDF (the LLM turns this into structured fields)."""
    import pdfplumber
    with pdfplumber.open(path) as pdf:
        return "\n".join((p.extract_text() or "") for p in pdf.pages)
