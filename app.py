"""
Options Margin Trading Dashboard
--------------------------------
Dealer view for naked short puts — formulas match
Dealer_Liquidation_Simulator_simpleVersion.xlsx and the AT/DT Options CR.

Run:
    cd Downloads\\options_margin_dashboard
    streamlit run app.py
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd
import streamlit as st

st.set_page_config(
    page_title="Options Margin Trading",
    page_icon="📉",
    layout="wide",
)


# ---------------------------------------------------------------------------
# Core math (Excel + CR)
# ---------------------------------------------------------------------------

@dataclass
class Position:
    id: str
    contracts: int
    stock: float
    strike: float
    premium: float
    put: float
    mult: float
    close_q: int


def money(n: float) -> str:
    sign = "-" if n < 0 else ""
    return f"{sign}${abs(n):,.0f}"


def pct(n: float | None) -> str:
    if n is None or n != n:  # NaN
        return "N/A"
    return f"{n * 100:.1f}%"


def account_status(
    nl: float,
    total_mm: float,
    mr: float | None,
    notify: float,
    remind: float,
    liquidation: float,
) -> str:
    if nl <= 0:
        return "ESCALATE"
    if total_mm == 0 or mr is None:
        return "NO MM"
    if mr < liquidation:
        return "LIQUIDATION"
    if mr < remind:
        return "REMIND"
    if mr <= notify:
        return "BELOW TARGET"
    return "ABOVE TARGET"


def calc_positions(
    positions: list[Position],
    cash: float,
    other_nmv: float,
    notify: float,
    remind: float,
    liquidation: float,
    stock_rate: float,
    strike_floor: float,
) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for p in positions:
        otm = max(p.stock - p.strike, 0.0)
        amr_per = max(stock_rate * p.stock - otm, strike_floor * p.strike, 0.0) * p.mult
        mm_per = p.put * p.mult + amr_per
        liability = p.contracts * p.put * p.mult
        total_mm = p.contracts * mm_per
        unrealised = (p.put - p.premium) * p.mult * p.contracts
        rows.append(
            {
                "id": p.id,
                "contracts": p.contracts,
                "stock": p.stock,
                "strike": p.strike,
                "premium": p.premium,
                "put": p.put,
                "mult": p.mult,
                "close_q": p.close_q,
                "liability": liability,
                "otm": otm,
                "amr_per": amr_per,
                "mm_per": mm_per,
                "total_mm": total_mm,
                "unrealised": unrealised,
            }
        )

    option_liability = sum(r["liability"] for r in rows)
    total_mm = sum(r["total_mm"] for r in rows)
    # Intentional double-count (Ares confirmed): liability in NLV and in MM
    nl = cash + other_nmv - option_liability
    mr = None if total_mm == 0 else nl / total_mm
    required_relief = max(0.0, total_mm - nl / notify)
    status = account_status(nl, total_mm, mr, notify, remind, liquidation)

    for r in rows:
        close_q = r["close_q"]
        remaining_mm = total_mm - close_q * r["mm_per"]
        r["buyback_cost"] = close_q * r["put"] * r["mult"]
        r["mm_released"] = close_q * r["mm_per"]
        r["mr_after_q"] = None if remaining_mm == 0 else nl / remaining_mm
        rem_full = total_mm - r["total_mm"]
        r["mr_after_full"] = None if rem_full == 0 else nl / rem_full

        if nl <= 0:
            r["min_q_notify"] = "ESCALATE"
        elif total_mm == 0 or (mr is not None and mr > notify):
            r["min_q_notify"] = 0
        elif r["mm_per"] <= 0:
            r["min_q_notify"] = "NOT ENOUGH"
        else:
            q = int(required_relief // r["mm_per"]) + 1
            r["min_q_notify"] = "NOT ENOUGH" if q > r["contracts"] else q

        if not (0 <= close_q <= r["contracts"]):
            r["q_status"] = "INVALID Q"
        elif nl <= 0:
            r["q_status"] = "ESCALATE"
        elif remaining_mm == 0:
            r["q_status"] = "NO MM"
        elif r["mr_after_q"] is not None and r["mr_after_q"] > notify:
            r["q_status"] = "ABOVE TARGET"
        else:
            r["q_status"] = "BELOW TARGET"

    worst = max(rows, key=lambda x: x["unrealised"]) if rows else None
    phase = simulate_phase1(rows, total_mm, nl, notify, liquidation)

    return {
        "option_liability": option_liability,
        "total_mm": total_mm,
        "nl": nl,
        "mr": mr,
        "required_relief": required_relief,
        "status": status,
        "rows": rows,
        "worst": worst,
        "phase": phase,
    }


def simulate_phase1(
    positions: list[dict[str, Any]],
    total_mm: float,
    nl: float,
    notify: float,
    liquidation: float,
) -> dict[str, Any]:
    steps: list[dict[str, Any]] = []
    mm = total_mm
    remaining = [dict(p) for p in positions if p["contracts"] > 0]

    def cur_mr() -> float | None:
        return None if mm == 0 else nl / mm

    start_mr = cur_mr()
    if nl <= 0:
        return {
            "steps": [{"close": "—", "action": "ESCALATE", "mm": mm, "mr": start_mr, "note": "NL ≤ 0"}],
            "final_mm": mm,
            "final_mr": start_mr,
            "done": "Escalate — NL ≤ 0",
        }
    if mm == 0 or start_mr is None:
        return {
            "steps": [{"close": "—", "action": "NO MM", "mm": 0.0, "mr": None, "note": "No MM"}],
            "final_mm": 0.0,
            "final_mr": None,
            "done": "No maintenance margin",
        }
    if start_mr >= liquidation:
        note = (
            "Above notify — no forced liquidation"
            if start_mr > notify
            else "Between liquidation and notify — notify/remind only"
        )
        return {
            "steps": [{"close": "—", "action": "NO FORCE", "mm": mm, "mr": start_mr, "note": note}],
            "final_mm": mm,
            "final_mr": start_mr,
            "done": note,
        }

    for _ in range(20):
        mr = cur_mr()
        if mm == 0 or mr is None:
            steps.append({"close": "—", "action": "NO MM", "mm": 0.0, "mr": None, "note": "No MM left"})
            break
        if mr > notify:
            steps.append({"close": "—", "action": "DONE", "mm": mm, "mr": mr, "note": "Restored above notify"})
            break
        if not remaining:
            steps.append(
                {
                    "close": "—",
                    "action": "EXHAUSTED",
                    "mm": mm,
                    "mr": mr,
                    "note": "No positions left",
                }
            )
            break

        remaining.sort(key=lambda x: x["unrealised"], reverse=True)
        pick = remaining.pop(0)
        mm = max(0.0, mm - pick["total_mm"])
        after = None if mm == 0 else nl / mm
        steps.append(
            {
                "close": pick["id"],
                "action": f"FULL CLOSE {pick['contracts']}",
                "mm": mm,
                "mr": after,
                "note": f"UR {money(pick['unrealised'])} · relief {money(pick['total_mm'])}",
            }
        )
        if after is not None and after > notify:
            steps.append(
                {"close": "—", "action": "DONE", "mm": mm, "mr": after, "note": "Restored above notify"}
            )
            break

    final_mr = None if mm == 0 else nl / mm
    done = (
        "Restored above notify"
        if final_mr is not None and final_mr > notify
        else "Still below notify after whole-position closes"
    )
    return {"steps": steps, "final_mm": mm, "final_mr": final_mr, "done": done}


def status_color(status: str) -> str:
    if status in {"ABOVE TARGET"} or status.startswith("Restored"):
        return "normal"
    if status in {"LIQUIDATION", "ESCALATE", "INVALID Q"}:
        return "inverse"
    return "off"


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------

st.title("Options Margin Trading Dashboard")
st.caption(
    "Naked short-put dealer view · Excel simulator formulas · CR thresholds "
    "Notify 135% / Remind 120% / Liquidation 105%"
)

with st.sidebar:
    st.header("Account inputs")
    cash = st.number_input("Cash (pre-block)", value=63000.0, step=1000.0)
    other_nmv = st.number_input("Other net market value", value=0.0, step=1000.0)
    notify = st.number_input("Notify level", value=1.35, step=0.01, format="%.2f")
    remind = st.number_input("Remind level", value=1.20, step=0.01, format="%.2f")
    liquidation = st.number_input("Liquidation level", value=1.05, step=0.01, format="%.2f")
    stock_rate = st.number_input("Stock-based AMR rate", value=0.20, step=0.01, format="%.2f")
    strike_floor = st.number_input("Strike-based floor", value=0.10, step=0.01, format="%.2f")
    st.divider()
    if st.button("Reset sample account", use_container_width=True):
        st.session_state.clear()
        st.rerun()

st.subheader("Short-put positions")
default_rows = pd.DataFrame(
    [
        {"id": "A", "contracts": 10, "stock": 75.0, "strike": 80.0, "premium": 2.0, "put": 12.0, "mult": 100, "close_q": 7},
        {"id": "B", "contracts": 3, "stock": 160.0, "strike": 170.0, "premium": 5.0, "put": 12.0, "mult": 100, "close_q": 2},
        {"id": "C", "contracts": 2, "stock": 250.0, "strike": 260.0, "premium": 8.0, "put": 10.0, "mult": 100, "close_q": 1},
    ]
)

edited = st.data_editor(
    default_rows,
    num_rows="dynamic",
    use_container_width=True,
    column_config={
        "id": st.column_config.TextColumn("Pos", width="small"),
        "contracts": st.column_config.NumberColumn("Contracts", min_value=0, step=1),
        "stock": st.column_config.NumberColumn("Stock $", format="%.2f"),
        "strike": st.column_config.NumberColumn("Strike $", format="%.2f"),
        "premium": st.column_config.NumberColumn("Premium $", format="%.2f"),
        "put": st.column_config.NumberColumn("Put mark $", format="%.2f"),
        "mult": st.column_config.NumberColumn("Mult", min_value=1, step=1),
        "close_q": st.column_config.NumberColumn("What-if Q", min_value=0, step=1),
    },
    hide_index=True,
    key="pos_editor",
)

positions: list[Position] = []
for _, row in edited.iterrows():
    positions.append(
        Position(
            id=str(row["id"]),
            contracts=int(row["contracts"] or 0),
            stock=float(row["stock"] or 0),
            strike=float(row["strike"] or 0),
            premium=float(row["premium"] or 0),
            put=float(row["put"] or 0),
            mult=float(row["mult"] or 100),
            close_q=int(row["close_q"] or 0),
        )
    )

model = calc_positions(
    positions,
    cash=cash,
    other_nmv=other_nmv,
    notify=notify,
    remind=remind,
    liquidation=liquidation,
    stock_rate=stock_rate,
    strike_floor=strike_floor,
)

st.subheader("Account status")
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("NLV / Net Liquidity", money(model["nl"]))
c2.metric("Total MM", money(model["total_mm"]))
c3.metric("Margin ratio", pct(model["mr"]))
c4.metric("MM relief to notify", money(model["required_relief"]))
c5.metric("Risk status", model["status"])

if model["status"] == "LIQUIDATION":
    st.error(f"Status: **{model['status']}** — forced liquidation path applies.")
elif model["status"] in {"REMIND", "BELOW TARGET"}:
    st.warning(f"Status: **{model['status']}** — notify/remind band; no forced close yet.")
elif model["status"] == "ESCALATE":
    st.error(f"Status: **{model['status']}** — NLV ≤ 0.")
else:
    st.success(f"Status: **{model['status']}**")

st.subheader("Position detail + dealer figures")
detail_rows = []
for r in model["rows"]:
    badge = " ← highest UR loss" if model["worst"] and r["id"] == model["worst"]["id"] else ""
    detail_rows.append(
        {
            "Pos": r["id"] + badge,
            "Option liability": money(r["liability"]),
            "AMR / contract": money(r["amr_per"]),
            "MM / contract": money(r["mm_per"]),
            "Position MM": money(r["total_mm"]),
            "Unrealised loss": money(r["unrealised"]),
            "MR after FULL close": pct(r["mr_after_full"]),
            "Min Q above notify": r["min_q_notify"],
        }
    )
st.dataframe(pd.DataFrame(detail_rows), use_container_width=True, hide_index=True)

st.subheader("What-if partial close")
whatif = []
for r in model["rows"]:
    whatif.append(
        {
            "Pos": r["id"],
            "Proposed Q": r["close_q"],
            "Buyback cost": money(r["buyback_cost"]),
            "MM released": money(r["mm_released"]),
            "MR after Q": pct(r["mr_after_q"]),
            "Q status": r["q_status"],
        }
    )
st.dataframe(pd.DataFrame(whatif), use_container_width=True, hide_index=True)

st.subheader("Phase 1 liquidation path")
st.caption(
    "Forced only when MR < liquidation. Then cancel STO (not modeled) and full-close "
    "highest unrealised-loss positions until MR > notify."
)
phase = model["phase"]
if phase["done"].startswith("Restored"):
    st.success(f"{phase['done']} · Final MM {money(phase['final_mm'])} · Final MR {pct(phase['final_mr'])}")
elif "no forced" in phase["done"].lower() or "notify/remind" in phase["done"].lower():
    st.info(f"{phase['done']} · Final MM {money(phase['final_mm'])} · Final MR {pct(phase['final_mr'])}")
else:
    st.warning(f"{phase['done']} · Final MM {money(phase['final_mm'])} · Final MR {pct(phase['final_mr'])}")

phase_df = pd.DataFrame(
    [
        {
            "Close": s["close"],
            "Action": s["action"],
            "MM after": money(s["mm"]),
            "MR after": pct(s["mr"]),
            "Note": s["note"],
        }
        for s in phase["steps"]
    ]
)
st.dataframe(phase_df, use_container_width=True, hide_index=True)

st.subheader("CR decision board")
cr = pd.DataFrame(
    [
        ["Config location", "Separate Options Margin Trading at security-account level", "Agreed"],
        ["Thresholds", "Notify 135% / Remind 120% / Liq 105% (AT: 26%/17%/5%)", "Agreed"],
        ["MR scope", "Account-level total MM vs NLV", "Agreed"],
        ["Phase 1 liquidation", "Cancel STO → full close by highest UR loss → above notify", "Agreed"],
        ["Dealer displays", "MR after full close + min Q above notify per position", "In CR"],
        ["Partial liquidation", "Later phase; what-if Q remains dealer-visible", "Deferred"],
        ["NL double-count", "Liability in NLV and MM — intentional (safer)", "Confirmed"],
        ["Assignment shortfall", "Phase 1 manual by Dealing", "Agreed"],
        ["NLV display", "NLV = Cash + other NMV − option liability (shown in account status)", "Included"],
    ],
    columns=["Topic", "Decision", "Status"],
)
st.dataframe(cr, use_container_width=True, hide_index=True)

with st.expander("Assumptions"):
    st.markdown(
        """
- Illustrative USD account; cash includes opening premiums  
- MM = current option liability + AMR  
- AMR/contract = max(stockRate × spot − OTM, strikeFloor × strike, 0) × multiplier  
- Buyback at current mark; no fees/slippage; NLV unchanged at execution  
- Single-position what-ifs are independent  
- No live orders — validate funding, liquidity, fills, and policy before desk action  
"""
    )
