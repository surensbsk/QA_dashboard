"""Streamlit version of the QA dashboard. Run: streamlit run streamlit_app.py"""
import time
from datetime import date, datetime

import altair as alt
import pandas as pd
import streamlit as st

from qa_dashboard.factory import make_dashboard

BUCKETS = {"passed": "Passed", "blocked": "Blocked", "failed": "Failed", "incomplete": "Incomplete", "not_run": "Not run"}
LEVELS = {"critical": "Critical", "high": "High", "medium": "Medium", "low": "Low"}
HEALTH = {"complete": "✅ Complete", "on_track": "🟢 On track", "at_risk": "🟡 At risk", "behind": "🔴 Behind",
          "not_started": "⚪ Not started", "unknown": "❔ Unknown", "no_data": "❔ No data"}

st.set_page_config(page_title="QA dashboard", page_icon="🧪", layout="wide")
dark = st.context.theme.type == "dark"
INK, GRID, SURFACE, ACCENT = ("#9c9c9c", "#2c3136", "#191c1f", "#338ced") if dark else ("#666666", "#e4e6ea", "#ffffff", "#257de0")
STATUS = ["#0aac23", "#fbb315", "#dc3c3d", ACCENT, "#484d52" if dark else "#d0d3d7"]
PRIORITY = ["#cce3fd", "#84b9f3", "#338ced", "#1757ac"] if dark else ["#0e3d7e", "#2370cd", "#519ced", "#84b9f3"]
st.html(f"""<style>
.stMainBlockContainer{{padding-top:2.5rem;max-width:1400px}}
[data-testid="stMetric"],.st-key-burnup,.st-key-defects,.st-key-status{{background:{SURFACE};box-shadow:0 1px 3px rgba(0,0,0,.06)}}
.st-key-view,.st-key-view .stRadio,.st-key-view [role="radiogroup"],.st-key-view [role="radiogroup"]>*{{width:100%}}
.st-key-view [role="radiogroup"]>*{{padding:.5rem .7rem;border-radius:10px;border:1px solid transparent}}
.st-key-view [role="radiogroup"]>*:hover{{background:{GRID}}}
.st-key-view [role="radiogroup"]>*:has(input:checked){{background:{ACCENT}1f;border-color:{ACCENT}}}
</style>""")


@st.cache_resource(show_spinner=False)
def dashboard():
    return make_dashboard()


def whole(x):
    """Fraction to whole percent, but 100 and 0 only when exact."""
    if x is None:
        return None
    return min(99, max(1, round(x * 100))) if 0 < x < 1 else round(x * 100)


def percent(x):
    return "–" if x is None else f"{whole(x)}%"


def number(x):
    return "–" if x is None else f"{x:,}"


def style(chart, height):
    return (chart.properties(height=height, background="transparent").configure_view(stroke=None)
            .configure_axis(labelColor=INK, gridColor=GRID, domain=False, ticks=False, labelFontSize=12, title=None)
            .configure_legend(labelColor=INK, orient="top", title=None, labelFontSize=12, symbolType="square"))


def burnup_chart(points):
    df = pd.DataFrame(points)
    df["date"] = pd.to_datetime(df["date"])
    base = alt.Chart(df).encode(x=alt.X("date:T", axis=alt.Axis(format="%b %d", grid=False, tickCount=8, labelOverlap=True)))
    kinds = alt.Scale(domain=["Planned", "Executed"], range=[INK, ACCENT])
    dashes = alt.Scale(domain=["Planned", "Executed"], range=[[6, 4], [1, 0]])
    lines = (base.transform_fold(["planned", "executed"], as_=["key", "tests"])
             .transform_filter("isValid(datum.tests)")
             .transform_calculate(kind="datum.key == 'planned' ? 'Planned' : 'Executed'")
             .mark_line(strokeWidth=2, strokeCap="round")
             .encode(y=alt.Y("tests:Q", axis=alt.Axis(tickCount=5)),
                     color=alt.Color("kind:N", scale=kinds, legend=alt.Legend(symbolType="stroke")),
                     strokeDash=alt.StrokeDash("kind:N", scale=dashes)))
    area = base.transform_filter("isValid(datum.executed)").mark_area(color=ACCENT, opacity=0.1).encode(y="executed:Q")
    near = alt.selection_point(nearest=True, on="pointermove", fields=["date"], empty=False, clear="pointerout")
    rule = base.mark_rule(color=INK).encode(
        opacity=alt.condition(near, alt.value(0.7), alt.value(0)),
        tooltip=[alt.Tooltip("date:T", title="Date", format="%b %d"), alt.Tooltip("planned:Q", title="Planned", format=","),
                 alt.Tooltip("executed:Q", title="Executed", format=",")]).add_params(near)
    return style(area + lines + rule, 290)


def stacked(teams, field, names, colors, title):
    """Horizontal stacked bars, one per team, in plan order."""
    rows = [{"team": t["team"], "kind": label, "order": i, "count": t[field][key]}
            for t in teams for i, (key, label) in enumerate(names.items()) if t[field][key]]
    chart = alt.Chart(pd.DataFrame(rows, columns=["team", "kind", "order", "count"])).mark_bar(
        size=16, stroke=SURFACE, strokeWidth=2).encode(
        y=alt.Y("team:N", sort=[t["team"] for t in teams], axis=alt.Axis(labelLimit=150, labelPadding=8)),
        x=alt.X("count:Q", axis=alt.Axis(tickMinStep=1, tickCount=5)),
        color=alt.Color("kind:N", scale=alt.Scale(domain=list(names.values()), range=colors)),
        order="order:Q",
        tooltip=[alt.Tooltip("team:N", title="Team"), alt.Tooltip("kind:N", title=title), alt.Tooltip("count:Q", title="Count", format=",")])
    return style(chart, max(120, 38 * len({r["team"] for r in rows}) + 60))


def wait_for_refresh(dash):
    with st.spinner("Loading data from SharePoint, qTest and Jira…"):
        while dash.refreshing:
            time.sleep(0.3)


def day(text):
    return date.fromisoformat(text) if text else None


def tile(column, label, value, note):
    column.metric(label, value, delta=note, delta_color="off", delta_arrow="off", border=True, height="stretch")


def defect_chart(d, phase):
    with st.container(border=True, key="defects", height="stretch"):
        st.markdown("**Open defects by team**")
        st.caption("Only defects linked to test runs in this phase." if phase else "From each team's Jira mapping, plus defects linked in qTest.")
        if any(t["open_total"] for t in d["teams"]):
            st.altair_chart(stacked(d["teams"], "open_defects", LEVELS, PRIORITY, "Priority"), width="stretch", theme=None)
        else:
            st.caption("No open defects.")


def status_chart(d):
    with st.container(border=True, key="status"):
        st.markdown("**Test run status by team**")
        if d["summary"]["total_runs"]:
            st.altair_chart(stacked(d["teams"], "counts", BUCKETS, STATUS, "Status"), width="stretch", theme=None)
        else:
            st.caption("No test runs.")


def overview(d, phase):
    s, open_defects = d["summary"], [x for x in d["defects"] if x["open"]]
    gap = None if s["due"] is None else s["executed"] - s["due"]
    k = st.columns([1.5, 1, 1, 1, 1])
    tile(k[0], "Executed against plan", percent(s["executed"] / s["planned"] if s["planned"] else None),
         f"{number(s['executed'])} of {number(s['planned'])} tests · {HEALTH[s['health']]}")
    k[1].metric("Due by yesterday", number(s["due"]), border=True, height="stretch",
                delta="Plan dates missing" if gap is None else f"{gap:+,} against due" if gap else "On plan",
                delta_color="normal" if gap else "off", delta_arrow="auto" if gap else "off")
    tile(k[2], "Pass rate", percent(s["pass_rate"]), f"{number(s['counts']['failed'])} failed")
    tile(k[3], "Blocked", number(s["counts"]["blocked"]), f"{number(s['counts']['incomplete'])} incomplete")
    tile(k[4], "Open defects", number(len(open_defects)), f"{severe(open_defects)} critical or high")
    if d["excluded"]:
        st.caption(f"{d['excluded']} plan rows without qTest data are left out of these totals.")

    one, two = st.columns([3, 2])
    with one.container(border=True, key="burnup", height="stretch"):
        st.markdown("**Planned and executed tests**")
        st.caption("Cumulative. Each test run is counted on the date of its latest result.")
        if d["burnup"]:
            st.altair_chart(burnup_chart(d["burnup"]), width="stretch", theme=None)
        else:
            st.caption("No plan rows with both dates and qTest data.")
    with two:
        defect_chart(d, phase)

    teams_tab, plan_tab = st.tabs(["Teams", "Execution plan"])
    config = {"Progress": st.column_config.ProgressColumn("Progress", format="%d%%", min_value=0, max_value=100),
              "Pass rate": st.column_config.NumberColumn("Pass rate", format="%d%%"),
              "Start": st.column_config.DateColumn(format="MMM D"), "End": st.column_config.DateColumn(format="MMM D")}

    def numbers(r):
        has_data = r["health"] != "no_data"
        return {"Schedule": HEALTH[r["health"]],
                "Progress": whole(min(1, r["executed"] / r["planned"])) if has_data and r["planned"] else None,
                "Planned": r["planned"], "Due": r["due"], "Executed": r["executed"] if has_data else None}

    with teams_tab:
        st.dataframe(pd.DataFrame([{"Team": t["team"], **numbers(t), **{v: t["counts"][b] for b, v in BUCKETS.items()},
                                    "Pass rate": whole(t["pass_rate"]), "Open defects": t["open_total"]} for t in d["teams"]]),
                     hide_index=True, width="stretch", column_config=config)
    with plan_tab:
        st.dataframe(pd.DataFrame([{"Team": r["team"], "Phase": r["phase"], "Start": day(r["start"]), "End": day(r["end"]), **numbers(r),
                                    "In qTest": None if r["error"] else r["total_runs"], "Pass rate": whole(r["pass_rate"]),
                                    "Owner": r["owner"], "qTest folder": r["qtest_folder"]} for r in d["plan"]]),
                     hide_index=True, width="stretch", column_config=config)


def qtest_execution(d, runs):
    s = d["summary"]
    k = st.columns(6)
    tile(k[0], "Test runs", number(s["total_runs"]), f"{number(s['executed'])} executed")
    for column, (bucket, label) in zip(k[1:], BUCKETS.items()):
        count = s["counts"][bucket]
        tile(column, label, number(count), f"{percent(count / s['total_runs'] if s['total_runs'] else None)} of runs")
    if d["excluded"]:
        st.caption(f"{d['excluded']} plan rows have no qTest data. See the data issues above.")
    status_chart(d)

    st.markdown("**Test runs**")
    left, right = st.columns([3, 2], vertical_alignment="bottom")
    chosen = left.pills("Status", list(BUCKETS), format_func=BUCKETS.get, selection_mode="multi", key="run_status")
    text = right.text_input("Search", placeholder="Test run, ID or defect key", key="run_search").strip().lower()
    rows = [r for r in runs if (not chosen or r["bucket"] in chosen)
            and text in " ".join([r["pid"], r["name"], *r["defects"]]).lower()]
    st.caption(f"{number(len(rows))} of {number(len(runs))} test runs")
    columns = ["ID", "Test run", "Team", "Phase", "Status", "Last run", "Defects"]
    st.dataframe(pd.DataFrame([[r["pid"], r["name"], ", ".join(r["teams"]), ", ".join(r["phases"]), r["status"], r["executed_on"],
                                ", ".join(r["defects"])] for r in rows], columns=columns),
                 hide_index=True, width="stretch", height=460,
                 column_config={"Test run": st.column_config.TextColumn(width="large"),
                                "Last run": st.column_config.DateColumn(format="MMM D")})


def jira_defects(d, phase):
    defects = d["defects"]
    open_defects = [x for x in defects if x["open"]]
    linked = sum(bool(x["runs"]) for x in open_defects)
    k = st.columns(4)
    tile(k[0], "Open defects", number(len(open_defects)), f"{number(len(defects))} in total")
    tile(k[1], "Critical or high", number(severe(open_defects)), f"{sum(x['level'] == 'critical' for x in open_defects)} critical")
    tile(k[2], "Linked to test runs", number(linked), f"{number(len(open_defects) - linked)} open without a run")
    tile(k[3], "Closed", number(len(defects) - len(open_defects)),
         f"{percent((len(defects) - len(open_defects)) / len(defects) if defects else None)} of all defects")
    defect_chart(d, phase)

    st.markdown("**Defects**")
    left, right = st.columns([3, 2], vertical_alignment="bottom")
    chosen = left.pills("Priority", list(LEVELS), format_func=LEVELS.get, selection_mode="multi", key="defect_priority")
    text = right.text_input("Search", placeholder="Key, summary or assignee", key="defect_search").strip().lower()
    with st.container(horizontal=True):
        only_open = st.toggle("Open only", value=True, key="only_open")
        only_linked = st.toggle("Linked to a test run", key="only_linked")
    rows = [x for x in defects if (x["open"] or not only_open) and (x["runs"] or not only_linked)
            and (not chosen or x["level"] in chosen) and text in f"{x['key']} {x['summary']} {x['assignee']}".lower()]
    st.caption(f"{number(len(rows))} of {number(len(defects))} defects")
    columns = ["Key", "Summary", "Priority", "Status", "Team", "Assignee", "Created", "Linked runs", "Jira"]
    order = columns if any(x["url"] for x in rows) else columns[:-1]   # sample data has no links
    st.dataframe(pd.DataFrame([[x["key"], x["summary"], x["priority"], x["status"], ", ".join(x["teams"]), x["assignee"],
                                day(x["created"]), ", ".join(x["runs"]), x["url"] or None] for x in rows], columns=columns),
                 hide_index=True, width="stretch", column_order=order,
                 column_config={"Jira": st.column_config.LinkColumn(display_text="Open"),
                                "Created": st.column_config.DateColumn(format="MMM D"),
                                "Summary": st.column_config.TextColumn(width="large")})


def severe(defects):
    return sum(x["level"] in ("critical", "high") for x in defects)


@st.fragment(run_every=60)
def auto_refresh(dash, shown):
    """Refresh old data in the background and redraw the app once something new has arrived."""
    dash.ensure_fresh()
    if (dash.snapshot["at"], dash.error) != shown:
        st.rerun(scope="app")


def main():
    dash = dashboard()
    # Navigation and filters sit above Refresh, but Refresh has to run first.
    nav, filters, footer = st.sidebar.container(), st.sidebar.container(), st.sidebar.container()
    if footer.button("Refresh", icon=":material/refresh:", width="stretch"):
        dash.ensure_fresh(force=True)
        wait_for_refresh(dash)
    dash.ensure_fresh()
    if not dash.snapshot:
        wait_for_refresh(dash)
    base = dash.view()
    if base["error"]:
        with st.container(border=True):
            st.markdown(":red[**Refresh failed**]" + (" · showing the last data that loaded" if base["ready"] else ""))
            st.text(base["error"])   # st.text: source messages are never read as Markdown
    if not base["ready"]:
        return
    auto_refresh(dash, (dash.snapshot["at"], dash.error))
    note = "Sample data · " if base["mode"] == "demo" else ""
    footer.caption(f"{note}Updated {datetime.fromisoformat(base['updated']):%b %d, %H:%M}")

    team = filters.selectbox("Team", ["", *base["filters"]["teams"]], format_func=lambda t: t or "All teams", key="team") or ""
    phase = filters.selectbox("Phase", ["", *base["filters"]["phases"]], format_func=lambda p: p or "All phases", key="phase") or ""
    d = dash.view(team, phase)
    s, open_defects = d["summary"], [x for x in d["defects"] if x["open"]]

    views = ["Overview", "qTest execution", "Jira defects"]
    nav.markdown("### QA dashboard")
    view = nav.radio("View", views, key="view", label_visibility="collapsed", captions=[
        f"{percent(s['executed'] / s['planned'] if s['planned'] else None)} of plan executed",
        f"{number(s['counts']['passed'])} passed · {number(s['counts']['failed'])} failed · {number(s['counts']['blocked'])} blocked",
        f"{number(len(open_defects))} open · {number(severe(open_defects))} critical or high"])

    st.title(view, anchor=False)
    if d["warnings"]:
        with st.expander(f"{len(d['warnings'])} data issue{'s' if len(d['warnings']) > 1 else ''} to check", icon=":material/warning:"):
            for warning in d["warnings"]:
                st.text(warning)
    if view == "Overview":
        overview(d, phase)
    elif view == "qTest execution":
        qtest_execution(d, dash.runs(team, phase))
    else:
        jira_defects(d, phase)


main()
