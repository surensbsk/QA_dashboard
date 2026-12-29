import io
import re
import time
from datetime import date, timedelta

import pytest
from openpyxl import Workbook

from app import create_app
from qa_dashboard import jira as jira_mod, qtest as qtest_mod
from qa_dashboard.config import ROOT
from qa_dashboard.http import SourceError
from qa_dashboard.jira import Jira, team_jql
from qa_dashboard.qtest import QTest
from qa_dashboard.service import Dashboard, planned_by
from qa_dashboard.sharepoint import share_id
from qa_dashboard.template import build_workbook
from qa_dashboard.workbook import parse_plan, parse_teams

import yaml


@pytest.fixture
def cfg():
    c = yaml.safe_load((ROOT / "config.yaml").read_text())
    c["mode"] = "demo"
    return c


def book(plan, teams):
    wb = Workbook()
    a, b = wb.active, wb.create_sheet("Team Mapping")
    a.title = "Execution Plan"
    for r in plan:
        a.append(r)
    for r in teams:
        b.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


TEAMS = [["Agile Team", "Jira Key", "Component", "qTest Project"], ["Alpha", "AL", None, 7], ["Beta", "SH", 'Be"ta', 7]]
HEAD = ["Team", "Phase", "qTest Folder", "Planned Tests", "Start Date", "End Date"]


def test_workbook_parsing(cfg):
    data = book([["Plan title"], [], HEAD,
                 ["Alpha", "ST", "R1/A", 10, date(2026, 12, 7), date(2026, 12, 11)],
                 [None, "IT", "R1/B", "x", "03/04/2026", date(2026, 12, 11)],
                 ["Gamma", "ST", "R1/C", 5, date(2026, 12, 9), date(2026, 12, 7)], ["Total", None, None, 15]], TEAMS)
    teams, _ = parse_teams(data, cfg["workbook"])
    plan, warnings = parse_plan(data, cfg["workbook"], teams)
    assert [(r["team"], r["planned"], r["qtest_project"]) for r in plan] == [("Alpha", 10, "7"), ("Alpha", 0, "7"), ("Gamma", 5, "")]
    assert len(warnings) == 4  # bad count, ambiguous date, unmapped team, reversed dates


def test_missing_column_names_the_column(cfg):
    with pytest.raises(SourceError, match="planned"):
        parse_plan(book([["Team"], ["Alpha"]], TEAMS), cfg["workbook"], {})


def test_planned_by_skips_weekends():
    row = {"planned": 10, "start": date(2026, 12, 11), "end": date(2026, 12, 14)}  # Fri-Mon
    assert [planned_by(row, date(2026, 12, d)) for d in (10, 11, 13, 14)] == [0, 5, 5, 10]


def test_jql(cfg):
    teams, _ = parse_teams(book([HEAD], TEAMS), cfg["workbook"])
    assert team_jql(teams["alpha"], cfg["jira"]) == 'project in ("AL") AND issuetype in ("Bug", "Defect")'
    assert team_jql(teams["beta"], cfg["jira"]).endswith('component in ("Be\\"ta")')
    shared = {"jira_jql": "", "jira_project": "SH", "jira_team": "A; B", "jira_team_field": "Agile Team"}
    assert team_jql(shared, cfg["jira"]).endswith('"Agile Team" in ("A", "B")')
    own = {"jira_jql": "a = 1 OR b = 2 ORDER BY key", "jira_project": "", "jira_team": ""}
    assert team_jql(own, cfg["jira"]) == "(a = 1 OR b = 2)"


def test_shared_project_needs_a_team_value(cfg):
    head = ["Team", "Jira Project", "Jira Team Value", "Jira JQL"]
    rows = [head, ["A", "SHOP, X", "a", None], ["B", "shop", None, None], ["C", "OWN", None, None], ["D", "SHOP", None, "filter = 1"]]
    teams, _ = parse_teams(book([HEAD], rows), cfg["workbook"])
    assert [k for k, t in teams.items() if t.get("jira_error")] == ["b"]


def test_blank_template_is_readable(cfg):
    data = build_workbook()
    teams, _ = parse_teams(data, cfg["workbook"])
    plan, warnings = parse_plan(data, cfg["workbook"], teams)
    assert (teams, plan, warnings) == ({}, [], ["Execution Plan: no plan rows found"])


def test_share_id():
    assert re.fullmatch(r"u![A-Za-z0-9_-]+", share_id("https://x.sharepoint.com/:x:/s/QA/abc?e=1"))


def test_qtest_client(monkeypatch):
    """Paging, path / PID resolution and defect links, using the shapes in the official API spec."""
    tree = {("releases", None): [{"id": 1, "pid": "RL-1", "name": "Release 1"}],
            ("test-cycles", "release"): [{"id": 2, "pid": "CL-3", "name": "Regression"}],
            ("test-suites", "test-cycle"): [{"id": 3, "pid": "TS-7", "name": "Suite A"}]}

    def fake(session, method, url, source, params=None):
        kind = url.rsplit("/", 1)[1]
        assert "/api/v3/projects/7/" in url and session.headers["Authorization"] == "Bearer tok"
        if kind == "test-runs":
            assert (params["parentId"], params["parentType"], params["expand"]) == (3, "test-suite", "descendants")
            runs = [{"id": 10, "pid": "TR-1", "name": "a", "properties": [],
                     "latest_test_log": {"id": 90, "status": "Failed", "exe_end_date": "2026-12-08T10:00:00+00:00"}},
                    {"id": 11, "pid": "TR-2", "name": "b", "properties": [{"field_name": "Status", "field_value_name": "Unexecuted"}]}]
            return {"total": 2, "items": runs[params["page"] - 1:params["page"]]}
        if kind == "linked-artifacts":
            pid = {"test-runs": "TC-5", "test-logs": "AL-9"}[params["type"]]
            return [{"id": params["ids"][0], "objects": [{"id": 1, "pid": pid}]}]
        return tree.get((kind, params.get("parentType")), [])

    monkeypatch.setattr(qtest_mod, "call_json", fake)
    client = QTest("https://q.example/", "tok")
    for ref in ("release 1 / Regression/Suite A", "TS-7", "test-suite:3", "https://q.example/p/7/portal/project#tab=testexecution&object=2&id=3"):
        assert client.resolve("7", ref) == ("test-suite", 3)
    runs = client.test_runs("7", "TS-7")
    assert [(r["status"], r["defects"]) for r in runs] == [("Failed", ["AL-9"]), ("Unexecuted", [])]
    with pytest.raises(SourceError, match="'Nope' not found"):
        client.resolve("7", "Release 1/Nope")


def issue(key):
    return {"key": key, "fields": {"summary": "<b>x</b>", "status": {"name": "Open", "statusCategory": {"key": "new"}},
                                   "priority": None, "assignee": None, "created": "2026-12-01T00:00:00.000+0000"}}


def test_jira_paging_and_bad_key_isolation(monkeypatch):
    def fake(session, method, url, source, json=None):
        if '"BAD-1"' in json["jql"]:
            raise SourceError("Jira: HTTP 400", 400)
        if json["jql"].startswith("project"):
            return {"issues": [issue("A-2")]} if json.get("nextPageToken") else {"issues": [issue("A-1")], "nextPageToken": "t"}
        return {"issues": [issue(k) for k in re.findall(r'"([^"]+)"', json["jql"])]}

    monkeypatch.setattr(jira_mod, "call_json", fake)
    client = Jira("https://j.example", "e", "t")
    assert [i["key"] for i in client.search("project = A")] == ["A-1", "A-2"]
    found, missing = client.by_keys({"A-1", "BAD-1", "A-3"})
    assert sorted(i["key"] for i in found) == ["A-1", "A-3"] and missing == ["BAD-1"]


def test_view_shared_runs_and_failures(cfg):
    """Runs shared by two rows count once; a failing folder is excluded, not shown as zero progress."""
    today = date.today()
    s, e = today - timedelta(20), today - timedelta(5)
    data = book([HEAD, ["Alpha", "ST", "ok", 4, s, e], ["Alpha", "IT", "ok", 0, s, e], ["Beta", "ST", "broken", 50, s, e]], TEAMS)

    class Q:
        def test_runs(self, project, folder):
            if folder == "broken":
                raise SourceError("qTest: HTTP 500", 500)
            return [{"project": project, "id": i, "pid": f"TR-{i}", "name": "t", "status": st, "defects": ["ZZ-1"] if i == 1 else [],
                     "executed_at": "2026-12-01T10:00:00+0000"} for i, st in enumerate(["Passed", "Failed", "Odd"])]

    class J:
        def search(self, jql):
            return []

        def by_keys(self, keys):
            return [Jira("https://j", "e", "t")._issue(issue("ZZ-1"))], []

    dash = Dashboard(cfg, load=lambda _: data, qtest=Q(), jira=J())
    dash.snapshot = dash.build()
    v = dash.view()
    assert (v["summary"]["planned"], v["summary"]["executed"], v["summary"]["due"], v["excluded"]) == (4, 2, 4, 1)
    assert {t["team"]: t["health"] for t in v["teams"]} == {"Alpha": "behind", "Beta": "no_data"}
    assert v["defects"][0]["teams"] == ["Alpha"] and v["defects"][0]["runs"] == ["TR-1"]
    assert any("Odd" in w for w in v["warnings"])
    assert dash.view(team="Beta")["defects"] == []
    assert [(r["pid"], r["phases"]) for r in dash.runs()] == [(f"TR-{i}", ["ST", "IT"]) for i in range(3)]
    assert dash.runs(team="Beta") == []


def test_demo_app(cfg):
    app = create_app(cfg)
    app.dashboard.snapshot = app.dashboard.build()
    app.dashboard._attempted = time.time()  # already fresh: no background refresh during the test
    client = app.test_client()
    d = client.get("/api/data?team=Payments&phase=System Test").get_json()
    assert d["ready"] and not d["warnings"] and len(d["plan"]) == 1
    assert client.get("/").status_code == 200


def test_streamlit_views_and_filters():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "streamlit_app.py"), default_timeout=30).run()
    assert not at.exception and at.title[0].value == "Overview" and len(at.metric) == 5
    before = at.metric[0].delta
    at.selectbox(key="team").select("Payments").run()
    assert not at.exception and at.metric[0].delta != before

    at.radio(key="view").set_value("qTest execution").run()     # the team filter carries over
    assert not at.exception and at.title[0].value == "qTest execution"
    runs = at.dataframe[0].value
    assert set(runs["Team"]) == {"Payments"} and len(runs) == int(at.metric[0].value)
    at.pills(key="run_status").set_value(["failed"]).run()
    assert set(at.dataframe[0].value["Status"]) == {"Failed"}

    at.radio(key="view").set_value("Jira defects").run()
    assert not at.exception and len(at.dataframe[0].value) == int(at.metric[0].value)
    at.text_input(key="defect_search").set_value("no such defect").run()
    assert not at.exception and at.dataframe[0].value.empty
