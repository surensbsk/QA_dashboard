"""Combine plan, execution and defects into a snapshot, and compute dashboard views from it."""
import logging
import os
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .http import SourceError
from .jira import Jira, team_jql
from .qtest import QTest
from .sharepoint import fetch_workbook
from .workbook import parse_plan, parse_teams

log = logging.getLogger(__name__)
BUCKETS = ["passed", "blocked", "failed", "incomplete", "not_run"]
EXECUTED = ("passed", "failed")
LEVELS = ["critical", "high", "medium", "low"]


def workdays(start, end):
    """Mon-Fri days from start to end inclusive; every day if the range is only a weekend."""
    days = [start + timedelta(d) for d in range((end - start).days + 1)]
    return [d for d in days if d.weekday() < 5] or days


def planned_by(row, day):
    """Tests that should be finished by the end of `day`, spread evenly over working days."""
    if not row["start"] or not row["end"]:
        return None
    if day >= row["end"]:
        return row["planned"]
    if day < row["start"]:
        return 0
    days = workdays(row["start"], row["end"])
    return row["planned"] * sum(d <= day for d in days) / len(days)


class Dashboard:
    def __init__(self, cfg, load=None, qtest=None, jira=None):
        self.cfg = cfg
        self.load = load or fetch_workbook
        self.make_qtest = (lambda: qtest) if qtest else (
            lambda: QTest(os.environ["QTEST_BASE_URL"], os.environ["QTEST_TOKEN"]))
        self.make_jira = (lambda: jira) if jira else (
            lambda: Jira(os.environ["JIRA_BASE_URL"], os.environ.get("JIRA_EMAIL"), os.environ["JIRA_TOKEN"]))
        self.tz = ZoneInfo(cfg["timezone"]) if cfg.get("timezone") else None
        self.snapshot, self.error = None, None
        self._attempted = 0.0
        self._lock = threading.Lock()
        self._bucket = {n.lower(): b for b, names in cfg["qtest"]["statuses"].items() for n in names}
        self._level = {n.lower(): p for p, names in cfg["jira"]["priorities"].items() for n in names}

    def today(self):
        return datetime.now(self.tz).date()

    # ---------- refresh ----------

    @property
    def refreshing(self):
        return self._lock.locked()

    def ensure_fresh(self, force=False):
        """Start a background refresh if the data is old. Never blocks the page."""
        age = time.time() - self._attempted
        if (force or age > self.cfg["refresh_minutes"] * 60) and self._lock.acquire(blocking=False):
            self._attempted = time.time()
            threading.Thread(target=self._refresh, daemon=True).start()

    def _refresh(self):
        try:
            self.snapshot, self.error = self.build(), None
        except SourceError as exc:          # keep showing the last good snapshot
            self.error = str(exc)
        except Exception:
            log.exception("Refresh failed")
            self.error = "Unexpected error during refresh; see the server log"
        finally:
            self._lock.release()

    def build(self):
        wb = self.cfg["workbook"]
        data = self.load(wb["source"])
        teams_data = self.load(wb["teams_source"]) if wb.get("teams_source") else data
        teams, warnings = parse_teams(teams_data, wb)
        plan, more = parse_plan(data, wb, teams)
        warnings += more
        self._load_runs(plan, warnings)
        defects = self._load_defects(plan, teams, warnings)
        return {"plan": plan, "defects": defects, "warnings": list(dict.fromkeys(warnings)),
                "at": datetime.now(self.tz).astimezone()}

    def _load_runs(self, plan, warnings):
        client, default = self.make_qtest(), str(self.cfg["qtest"].get("default_project_id") or "")
        targets = {}
        for row in plan:
            row["qtest_project"] = row["qtest_project"] or default
            targets[(row["qtest_project"], row["qtest_folder"])] = None

        def fetch(target):
            project, folder = target
            if not project or not folder:
                return "no qTest project ID or folder is mapped"
            try:
                return client.test_runs(project, folder)
            except SourceError as exc:
                return str(exc)

        with ThreadPoolExecutor(6) as pool:
            targets = dict(zip(targets, pool.map(fetch, targets)))
        unknown = set()
        for row in plan:
            result = targets[(row["qtest_project"], row["qtest_folder"])]
            row["error"] = result if isinstance(result, str) else None
            row["runs"] = [] if row["error"] else result
            if row["error"]:
                warnings.append(f"{row['team']} / {row['phase']}: no execution data, left out of the totals ({result})")
            for run in row["runs"]:
                run["bucket"] = self._bucket.get(run["status"].lower())
                if not run["bucket"]:
                    unknown.add(run["status"])
                    run["bucket"] = "incomplete"
        for status in sorted(unknown):
            warnings.append(f"qTest status '{status}' is not mapped in config.yaml, counted as incomplete")

    def _load_defects(self, plan, teams, warnings):
        client, found = self.make_jira(), {}

        def add(issue):
            return found.setdefault(issue["key"], {
                **issue, "teams": set(), "level": self._level.get(issue["priority"].lower(), "medium")})

        def fetch(team):
            if team.get("jira_error"):
                return team["jira_error"]
            jql = team_jql(team, self.cfg["jira"])
            if not jql:
                return "no Jira project or JQL in the team mapping"
            try:
                return client.search(jql)
            except SourceError as exc:
                return str(exc)

        with ThreadPoolExecutor(4) as pool:
            for team, result in zip(teams.values(), pool.map(fetch, teams.values())):
                if isinstance(result, str):
                    warnings.append(f"{team['team']}: defects may be incomplete ({result})")
                    continue
                for issue in result:
                    add(issue)["teams"].add(team["team"])

        # Defects testers linked in qTest that the team queries did not return.
        extra = {k for row in plan for run in row["runs"] for k in run["defects"]} - set(found)
        if extra:
            try:
                issues, missing = client.by_keys(extra)
                for issue in issues:
                    add(issue)
                if missing:
                    warnings.append("Linked in qTest but not readable in Jira (moved, deleted or no access): "
                                    + ", ".join(sorted(missing)[:10])
                                    + (f" and {len(missing) - 10} more" if len(missing) > 10 else ""))
            except SourceError as exc:
                warnings.append(f"{len(extra)} defects linked in qTest could not be loaded ({exc})")
        for row in plan:
            for run in row["runs"]:
                for key in run["defects"]:
                    if key in found:
                        found[key]["teams"].add(row["team"])
        return found

    # ---------- view ----------

    def _summary(self, rows, today):
        """Totals over rows that have qTest data; shared runs are counted once."""
        rows = [r for r in rows if not r["error"]]
        runs = {(r["project"], r["id"]): r for row in rows for r in row["runs"]}.values()
        counts = Counter(r["bucket"] for r in runs)
        executed = sum(counts[b] for b in EXECUTED)
        planned = sum(r["planned"] for r in rows)
        # Work planned for today is not late until today is over.
        dues = [planned_by(r, today - timedelta(1)) for r in rows]
        due = round(sum(dues)) if dues and None not in dues else None
        return {"planned": planned, "due": due, "executed": executed, "total_runs": len(runs),
                "counts": {b: counts[b] for b in BUCKETS},
                "pass_rate": counts["passed"] / executed if executed else None,
                "health": self._health(rows, planned, due, executed, today)}

    def _health(self, rows, planned, due, executed, today):
        if not rows:
            return "no_data"
        if not planned or due is None:
            return "unknown"
        if executed >= planned:
            return "complete"
        if due == 0:
            return "not_started" if all(r["start"] > today for r in rows) and not executed else "on_track"
        ratio, limits = executed / due, self.cfg["thresholds"]
        if ratio < limits["behind"]:
            return "behind"
        return "at_risk" if ratio < limits["at_risk"] else "on_track"

    def _burnup(self, rows, today):
        rows = [r for r in rows if not r["error"] and r["start"] and r["end"]]
        if not rows:
            return []
        per_day = Counter()
        for run in {(r["project"], r["id"]): r for row in rows for r in row["runs"]}.values():
            if run["bucket"] in EXECUTED and run["executed_at"]:
                per_day[datetime.fromisoformat(run["executed_at"]).astimezone(self.tz).date()] += 1
        first, last = min(r["start"] for r in rows), max(r["end"] for r in rows)
        if per_day:
            last = max(last, min(max(per_day), today))
        done = sum(n for d, n in per_day.items() if d < first)
        out = []
        for i in range((last - first).days + 1):
            day = first + timedelta(i)
            done += per_day[day]
            out.append({"date": day.isoformat(), "planned": round(sum(planned_by(r, day) for r in rows)),
                        "executed": done if day <= today else None})
        return out

    def runs(self, team="", phase=""):
        """Individual qTest runs for the filters; a run shared by several plan rows is listed once."""
        out = {}
        for row in self.snapshot["plan"] if self.snapshot else []:
            if (team and row["team"] != team) or (phase and row["phase"] != phase):
                continue
            for run in row["runs"]:
                item = out.setdefault((run["project"], run["id"]), {
                    **{k: run[k] for k in ("pid", "name", "status", "bucket", "defects")}, "teams": [], "phases": [],
                    "executed_on": datetime.fromisoformat(run["executed_at"]).astimezone(self.tz).date()
                    if run["executed_at"] else None})
                for key, value in (("teams", row["team"]), ("phases", row["phase"])):
                    if value not in item[key]:
                        item[key].append(value)
        return list(out.values())

    def view(self, team="", phase=""):
        base = {"mode": self.cfg["mode"], "refreshing": self.refreshing, "error": self.error, "ready": False}
        snap = self.snapshot
        if not snap:
            return base
        today, plan = self.today(), snap["plan"]
        rows = [r for r in plan if (not team or r["team"] == team) and (not phase or r["phase"] == phase)]
        linked = {}
        for row in rows:
            for run in row["runs"]:
                for key in run["defects"]:
                    linked.setdefault(key, {})[(run["project"], run["id"])] = run["pid"]
        # Jira does not know about test phases, so a phase filter keeps only defects linked to its runs.
        defects = [{**d, "teams": sorted(d["teams"]), "runs": sorted(linked.get(k, {}).values())}
                   for k, d in snap["defects"].items()
                   if (k in linked if phase else not team or team in d["teams"])]
        defects.sort(key=lambda d: (not d["open"], LEVELS.index(d["level"]), -len(d["runs"]), d["key"]))

        names = list(dict.fromkeys(r["team"] for r in rows))
        if not phase:
            extra = {t for d in defects for t in d["teams"]} - set(names)
            names += sorted(t for t in extra if not team or t == team)
        teams = []
        for name in names:
            own = [d for d in defects if name in d["teams"] and d["open"]]
            levels = Counter(d["level"] for d in own)
            mine = [r for r in rows if r["team"] == name]
            teams.append({"team": name, **self._summary(mine, today),
                          "open_defects": {lv: levels[lv] for lv in LEVELS}, "open_total": len(own)})
        plan_rows = [{k: r[k] for k in ("id", "team", "phase", "owner", "qtest_folder", "error")}
                     | {"start": r["start"] and r["start"].isoformat(), "end": r["end"] and r["end"].isoformat()}
                     | self._summary([r], today) | {"planned": r["planned"]} for r in rows]
        return {**base, "ready": True, "updated": snap["at"].isoformat(), "today": today.isoformat(),
                "warnings": snap["warnings"], "excluded": sum(bool(r["error"]) for r in rows),
                "filters": {"teams": sorted({r["team"] for r in plan} | {t for d in snap["defects"].values() for t in d["teams"]}),
                            "phases": list(dict.fromkeys(r["phase"] for r in plan))},
                "summary": self._summary(rows, today), "burnup": self._burnup(rows, today),
                "teams": teams, "plan": plan_rows, "defects": defects}
