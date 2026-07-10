"""
pipeline_lineage.py
───────────────────────────────────────────────────────────────────────────────
NM Series Fund Dashboard — Pipeline Lineage (single view)

A source-to-final flow diagram, reading LEFT → RIGHT, in the NM design system:

    ┌ src 1 ┐
    ┌ src 2 ┐
    ┌  ...  ┐──fan-in──▶ [ merged ] ─▶ transform 1 ─▶ transform 2 ─▶ FINAL
    ┌ src 7 ┘                          (4 sequential transform stages)

Every node is coloured GREEN / YELLOW / RED based on how recently it refreshed
versus its SLA. Edit pipeline_metadata.csv to change the diagram data.
Run it standalone:  `streamlit run pipeline_lineage.py`
or call render_pipeline_lineage() from your own app.

Depends on nm_theme.py (already in the repo) for fonts, colours, CSS.
───────────────────────────────────────────────────────────────────────────────
"""

import csv
from datetime import datetime, timedelta
from html import escape
from pathlib import Path

import streamlit as st

from nm_theme import nm_inject_css, NM_NAVY


METADATA_CSV = Path(__file__).with_name("pipeline_metadata.csv")


# ═════════════════════════════════════════════════════════════════════════════
# 1. REFRESH STATUS  (GREEN / YELLOW / RED)
# ═════════════════════════════════════════════════════════════════════════════
# GREEN  — refreshed within its SLA window            → healthy
# YELLOW — past SLA but inside the grace window        → getting stale
# RED    — well past SLA, or the load explicitly failed → overdue / broken

STATUS_STYLE = {
    "green":  {"bg": "#EAF4DF", "border": "#4B7F25", "text": "#24520A",
               "dot": "#49A62D", "label": "Fresh"},
    "yellow": {"bg": "#FFF5E4", "border": "#D38918", "text": "#8A5709",
               "dot": "#F0B000", "label": "Stale"},
    "red":    {"bg": "#FCEDED", "border": "#A92E31", "text": "#A92E31",
               "dot": "#DF4A3D", "label": "Overdue"},
}


def _humanize(delta: timedelta) -> str:
    """'3h ago', '25m ago', '2d ago'."""
    secs = int(delta.total_seconds())
    if secs < 3600:
        return f"{max(secs // 60, 1)}m ago"
    if secs < 86400:
        return f"{secs // 3600}h ago"
    return f"{secs // 86400}d ago"


def refresh_status(last_refresh: datetime, sla_hours: float,
                   failed: bool = False, now: datetime = None):
    """
    Return (status_key, age_label) for a table.

    status_key ∈ {"green","yellow","red"}.  A table is YELLOW once it passes its
    SLA and RED once it passes 1.5× its SLA (or if the load failed outright).
    """
    now = now or datetime.now()
    if failed:
        return "red", "load failed"
    age = now - last_refresh
    age_h = age.total_seconds() / 3600
    label = _humanize(age)
    if age_h <= sla_hours:
        return "green", label
    if age_h <= sla_hours * 1.5:
        return "yellow", label
    return "red", label


def _html(value) -> str:
    return escape(str(value), quote=True)


# ═════════════════════════════════════════════════════════════════════════════
# 2. PIPELINE METADATA
# ═════════════════════════════════════════════════════════════════════════════
# The diagram reads table metadata from pipeline_metadata.csv. Edit that CSV to
# change table names, source systems, relative refresh times, SLAs, and flags.

def _truthy(value) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "y"}


def _csv_text(row, key, default=""):
    value = row.get(key, default)
    return default if value is None else str(value).strip()


def _csv_float(row, key, default=0.0):
    raw = _csv_text(row, key, "")
    return float(raw) if raw else default


def load_refresh_metadata(now: datetime = None, csv_path: Path = METADATA_CSV):
    """
    CSV-backed metadata. Each row has hours_since_refresh, sla_hours, and flags.

    ── Wire it to Snowflake (Streamlit in Snowflake) ─────────────────────────
        SELECT table_name,
               DATEDIFF('minute', last_altered, CURRENT_TIMESTAMP()) / 60.0
                   AS hours_since_refresh
        FROM   NM_ANALYTICS.INFORMATION_SCHEMA.TABLES
        WHERE  table_schema IN ('RAW_RAW','RAW_STAGING','RAW_MARTS');
    ──────────────────────────────────────────────────────────────────────────
    """
    now = now or datetime.now()
    rows = []
    with csv_path.open(newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            rows.append(row)

    rows.sort(key=lambda r: _csv_float(r, "order", 0))

    sources = []
    transforms = []
    merged = None
    for row in rows:
        stage = _csv_text(row, "stage").lower()
        hours_since_refresh = _csv_float(row, "hours_since_refresh", 0)
        node = {
            "name": _csv_text(row, "name"),
            "system": _csv_text(row, "system"),
            "kind": _csv_text(row, "kind"),
            "last": now - timedelta(hours=hours_since_refresh),
            "sla": _csv_float(row, "sla_hours", 24),
            "failed": _truthy(row.get("failed")),
            "final": _truthy(row.get("final")),
        }
        if stage == "source":
            sources.append(node)
        elif stage == "merged":
            merged = node
        elif stage == "transform":
            transforms.append(node)

    if merged is None:
        raise ValueError(f"{csv_path} must contain one row with stage=merged")

    # attach computed status to every node
    def enrich(node):
        status, label = refresh_status(
            node["last"], node["sla"], node.get("failed", False), now)
        node["status"], node["age"] = status, label
        return node

    return (
        [enrich(s) for s in sources],
        enrich(merged),
        [enrich(t) for t in transforms],
    )


# ═════════════════════════════════════════════════════════════════════════════
# 3. HTML BUILDERS  (pure string functions — no Streamlit, easy to test)
# ═════════════════════════════════════════════════════════════════════════════

def _node_card(title, subtitle, status, age, *, final=False, min_h=78):
    """One table node: coloured top accent + status dot + relative-time pill."""
    s = STATUS_STYLE[status]
    crown = (
        f'<span style="font-family:\'Oswald\',sans-serif;font-size:9px;'
        f'letter-spacing:.08em;color:#FFB500;background:#003366;'
        f'padding:1px 6px;border-radius:9px;margin-left:6px;">FINAL</span>'
        if final else ""
    )
    return f"""
    <div style="background:{s['bg']};border:1.5px solid {s['border']};
                border-top:5px solid {s['border']};border-radius:8px;
                padding:11px 13px 10px;min-height:{min_h}px;
                display:flex;flex-direction:column;justify-content:space-between;">
      <div>
        <div style="display:flex;align-items:center;justify-content:space-between;">
          <span style="font-family:Arial,sans-serif;font-size:13px;
                       font-weight:800;letter-spacing:0;color:#071527;">
            {_html(title)}</span>{crown}
        </div>
        <div style="font-size:11px;color:#526071;margin-top:2px;">{_html(subtitle)}</div>
      </div>
      <div style="display:flex;align-items:center;gap:6px;margin-top:9px;">
        <span style="width:8px;height:8px;border-radius:50%;background:{s['dot']};
                     display:inline-block;box-shadow:0 0 0 3px {s['dot']}22;"></span>
        <span style="font-size:11px;font-weight:600;color:{s['text']};">{_html(age)}</span>
      </div>
    </div>"""


# Fixed geometry for the vertical source stack, shared by the source column and
# the fan-in SVG so the converging lines land exactly on each card's centre.
SRC_CARD_H = 56   # px per source card (box-sizing: border-box)
SRC_GAP    = 8    # px vertical gap between source cards


def _source_card(s) -> str:
    """Compact source node for the vertical left-hand stack."""
    st_ = STATUS_STYLE[s["status"]]
    return f"""
    <div style="height:{SRC_CARD_H}px;box-sizing:border-box;background:{st_['bg']};
                border:1.5px solid {st_['border']};border-left:5px solid {st_['border']};
                border-radius:7px;padding:7px 10px;display:flex;align-items:center;gap:9px;">
      <span style="width:9px;height:9px;border-radius:50%;background:{st_['dot']};
                   flex:0 0 auto;box-shadow:0 0 0 3px {st_['dot']}22;"></span>
      <div style="min-width:0;">
        <div style="font-family:Arial,sans-serif;font-size:12px;font-weight:800;
                    color:#071527;line-height:1.08;">{_html(s['name'])}</div>
        <div style="font-size:10.5px;color:#536071;line-height:1.25;">{_html(s['system'])} ·
          <span style="color:{st_['text']};font-weight:600;">{_html(s['age'])}</span></div>
      </div>
    </div>"""


def build_sources_column(sources) -> str:
    """The 7 source tables, stacked vertically on the left."""
    H = len(sources) * SRC_CARD_H + (len(sources) - 1) * SRC_GAP
    cards = "".join(_source_card(s) for s in sources)
    return (f'<div style="display:flex;flex-direction:column;gap:{SRC_GAP}px;'
            f'width:190px;height:{H}px;flex:0 0 auto;margin-left:2px;">{cards}</div>')


def build_funnel_svg(sources) -> str:
    """
    Horizontal fan-in: one line per source, coloured by that source's status,
    converging left→right onto the merged-table node. Geometry is tied to
    SRC_CARD_H / SRC_GAP so each line starts at its card's vertical centre.
    """
    n = len(sources)
    H = n * SRC_CARD_H + (n - 1) * SRC_GAP
    W = 94
    cy = H / 2
    paths = ""
    for i, s in enumerate(sources):
        y = i * (SRC_CARD_H + SRC_GAP) + SRC_CARD_H / 2
        c = STATUS_STYLE[s["status"]]["dot"]
        paths += (
            f'<path d="M 1 {y:.1f} C {W*0.5:.1f} {y:.1f}, '
            f'{W*0.5:.1f} {cy:.1f}, {W-5:.1f} {cy:.1f}" '
            f'fill="none" stroke="{c}" stroke-width="2" opacity="0.8" '
            f'vector-effect="non-scaling-stroke"/>'
        )
    # arrowhead pointing right into the merge node
    paths += (
        f'<path d="M {W-10:.1f} {cy-5:.1f} L {W-3:.1f} {cy:.1f} '
        f'L {W-10:.1f} {cy+5:.1f}" fill="none" stroke="{NM_NAVY}" '
        f'stroke-width="2" vector-effect="non-scaling-stroke"/>'
    )
    return (f'<svg viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
            f'style="display:block;flex:0 0 auto;">{paths}</svg>')


def build_merge_node(merged) -> str:
    """The single merged table — vertical card, centred in the flow row."""
    s = STATUS_STYLE[merged["status"]]
    return f"""
    <div style="flex:0 0 auto;width:216px;background:{s['bg']};
                border:1.5px solid {s['border']};border-top:5px solid {s['border']};
                border-radius:8px;padding:13px 14px;text-align:center;">
      <div style="font-family:Arial,sans-serif;font-size:9px;font-weight:700;
                  letter-spacing:.12em;color:#9BA7B5;">{_html(merged['kind'])}</div>
      <div style="font-family:Arial,sans-serif;font-size:15px;font-weight:800;
                  color:#071527;margin:2px 0 5px;">{_html(merged['name'])}</div>
      <div style="display:flex;align-items:center;justify-content:center;gap:6px;">
        <span style="width:8px;height:8px;border-radius:50%;background:{s['dot']};
                     box-shadow:0 0 0 3px {s['dot']}22;"></span>
        <span style="font-size:11px;font-weight:600;color:{s['text']};">
          {_html(s['label'])} · {_html(merged['age'])}</span>
      </div>
    </div>"""


def _h_arrow() -> str:
    return (f'<div style="flex:0 0 auto;color:{NM_NAVY};font-size:16px;'
            f'font-weight:700;padding:0 2px;">&#8594;</div>')


def build_transform_chain(transforms) -> str:
    """Transform stages, left→right: STG → INT → INT → FINAL, arrows between."""
    n = len(transforms)
    cells = ""
    for i, t in enumerate(transforms):
        cells += (
            '<div style="width:160px;flex:0 0 auto;">'
            + _node_card(t["name"], t["kind"], t["status"], t["age"],
                         final=t.get("final", False), min_h=92)
            + "</div>"
        )
        if i < n - 1:
            cells += _h_arrow()
    return f'<div style="display:flex;align-items:center;gap:8px;">{cells}</div>'


def build_legend(sources, merged, transforms) -> str:
    all_nodes = sources + [merged] + transforms
    counts = {"green": 0, "yellow": 0, "red": 0}
    for nd in all_nodes:
        counts[nd["status"]] += 1
    total = len(all_nodes)

    def chip(key, text):
        s = STATUS_STYLE[key]
        return (f'<span style="display:inline-flex;align-items:center;gap:6px;'
                f'font-size:12px;color:#203047;">'
                f'<span style="width:11px;height:11px;border-radius:3px;'
                f'background:{s["border"]};display:inline-block;"></span>{text}</span>')

    return f"""
    <div style="display:flex;align-items:center;justify-content:space-between;
                flex-wrap:wrap;gap:12px;background:#fff;border:1px solid #DDE6F1;
                border-radius:9px;padding:10px 16px;margin-bottom:15px;">
      <div style="display:flex;gap:20px;flex-wrap:wrap;">
        {chip('green',  'Green — fresh, within SLA')}
        {chip('yellow', 'Yellow — stale, past SLA')}
        {chip('red',    'Red — overdue or load failed')}
      </div>
      <div style="font-family:Arial,sans-serif;font-size:12px;letter-spacing:0;
                  color:#003366;">
        {total} TABLES ·
        <span style="color:{STATUS_STYLE['green']['border']};">{counts['green']} fresh</span> ·
        <span style="color:{STATUS_STYLE['yellow']['border']};">{counts['yellow']} stale</span> ·
        <span style="color:{STATUS_STYLE['red']['border']};">{counts['red']} overdue</span>
      </div>
    </div>"""


def build_section_label(text) -> str:
    return (f'<p style="font-family:Arial,sans-serif;text-transform:uppercase;'
            f'letter-spacing:.05em;font-size:12.5px;font-weight:800;color:#66758A;'
            f'margin:2px 0 16px;">{_html(text)}</p>')


# ═════════════════════════════════════════════════════════════════════════════
# 4. RENDER  (call this as a tab body, or standalone below)
# ═════════════════════════════════════════════════════════════════════════════

def render_pipeline_lineage(now: datetime = None):
    sources, merged, transforms = load_refresh_metadata(now)

    # One left-to-right row:  sources ─fan─▶ merge ─▶ T1 ─▶ T2 ─▶ T3 ─▶ FINAL
    flow = (
        '<div style="display:flex;align-items:center;gap:6px;'
        'overflow-x:auto;padding:0 2px 22px;">'
        + build_sources_column(sources)
        + build_funnel_svg(sources)
        + build_merge_node(merged)
        + _h_arrow()
        + build_transform_chain(transforms)
        + "</div>"
    )

    html = (
        build_legend(sources, merged, transforms)
        + '<div style="background:#fff;border:1px solid #DDE6F1;border-radius:11px;'
          'padding:18px 20px 22px;min-height:514px;">'
        + build_section_label("Source systems → merge → transforms → final")
        + flow
        + "</div>"
    )
    # strip 4+ space indents so Streamlit doesn't treat lines as code blocks
    cleaned = "\n".join(line.lstrip() for line in html.splitlines())
    st.markdown(cleaned, unsafe_allow_html=True)


# ═════════════════════════════════════════════════════════════════════════════
# 5. STANDALONE APP
# ═════════════════════════════════════════════════════════════════════════════

def render_header():
    """Minimal NM header: brand + 'Investments' + a single live-data badge.
    No tabs, no subtitle — this app is the lineage view and nothing else."""
    st.markdown("""
    <div style="background:#003D73;border-radius:10px;padding:0 25px;
                min-height:64px;box-sizing:border-box;margin-bottom:16px;display:flex;align-items:center;
                justify-content:space-between;">
      <div style="display:flex;align-items:baseline;gap:10px;">
        <span style="color:#FFB500;font-family:Arial,sans-serif;font-weight:800;
                     font-size:23px;line-height:1;letter-spacing:.01em;">
          Northwestern Mutual</span>
        <span style="color:#D7E6F7;font-size:16px;font-weight:400;">— Investments</span>
      </div>
      <span style="background:#FFB500;color:#003366;font-family:Arial,sans-serif;
                   font-weight:800;text-transform:uppercase;letter-spacing:0;
                   font-size:11px;padding:5px 12px;border-radius:20px;">
        &#9679; Live data</span>
    </div>
    """.replace("    ", ""), unsafe_allow_html=True)


def main():
    st.set_page_config(
        page_title="Northwestern Mutual · Investments",
        page_icon="📊",
        layout="wide",
        initial_sidebar_state="collapsed",
    )
    nm_inject_css()
    render_header()
    render_pipeline_lineage()


if __name__ == "__main__":
    main()
