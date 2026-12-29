"""Generated sample data, so the dashboard runs before any credentials exist."""
import random
from datetime import date, datetime, timedelta, timezone

from .service import workdays
from .template import build_workbook

TEAMS = [  # team, jira project, jira component, lead, pace versus plan
    ("Payments", "PAY", "", "Lead A", 1.02), ("Checkout", "SHOP", "Checkout", "Lead B", 0.88),
    ("Catalog", "SHOP", "Catalog", "Lead C", 1.0), ("Identity", "IDN", "", "Lead D", 0.62),
    ("Mobile App", "MOB", "", "Lead E", 0.97), ("Reporting", "RPT", "", "Lead F", 1.05)]
PHASES = [("System Test", -24, -7), ("Integration", -10, 5), ("Regression", 3, 17)]


def sample_workbook(today=None):
    today, rng, plan, teams = today or date.today(), random.Random(7), [], []
    for name, project, component, lead, _ in TEAMS:
        for phase, start, end in PHASES:
            plan.append([name, phase, rng.randrange(30, 90), today + timedelta(start), today + timedelta(end),
                         f"Release 1 / {name} / {phase}", lead])
        teams.append([name, project, "component" if component else "", component, "", 1001, f"Release 1 / {name}", lead])
    return build_workbook(teams, plan)


class DemoQTest:
    def __init__(self, today=None):
        self.today = today or date.today()

    def test_runs(self, project, folder):
        _, team, phase = [p.strip() for p in folder.split("/")]
        rng = random.Random(folder)
        index = [t[0] for t in TEAMS].index(team) * 3 + [p[0] for p in PHASES].index(phase)
        source = random.Random(7)
        planned = [source.randrange(30, 90) for _ in range(index + 1)][-1]
        start, end = (self.today + timedelta(d) for d in PHASES[index % 3][1:])
        days, pace = workdays(start, end), TEAMS[index // 3][4]
        passed_days = [d for d in days if d < self.today]
        done = min(planned, round(planned * len(passed_days) / len(days) * pace))
        runs = []
        for i in range(planned):
            run = {"project": project, "id": index * 1000 + i, "pid": f"TR-{index * 100 + i + 1}",
                   "name": f"{team} scenario {i + 1}", "status": "Unexecuted", "executed_at": None, "defects": []}
            if i < done:
                run["status"] = rng.choices(["Passed", "Failed"], [88, 12])[0]
                day = passed_days[i * len(passed_days) // done]
                run["executed_at"] = datetime(day.year, day.month, day.day, 12, tzinfo=timezone.utc).isoformat()
                if run["status"] == "Failed":
                    prefix = TEAMS[index // 3][1]
                    base = 100 + index // 3 * 50
                    run["defects"] = [f"{prefix}-{base + rng.randrange(12)}"]
            elif passed_days and i < done + 4:
                run["status"] = rng.choice(["Blocked", "Blocked", "Incomplete"])
            runs.append(run)
        return runs


class DemoJira:
    SUBJECTS = ["Total is wrong after discount", "Page times out under load", "Validation message missing",
                "Session drops after refresh", "Export has duplicate rows", "Button disabled on small screens",
                "Date shown in wrong timezone", "Retry creates a second record", "Search ignores filters",
                "Email sent twice", "Audit entry missing", "Label truncated"]

    def search(self, jql):
        for i, (name, project, component, _, _) in enumerate(TEAMS):
            if f'"{project}"' in jql and (not component or f'"{component}"' in jql):
                return [self._issue(i, project, n) for n in range(12)]
        return []

    def by_keys(self, keys):
        return [], sorted(keys)

    def _issue(self, i, project, n):
        rng = random.Random(f"{project}{i}{n}")
        status = rng.choice(["Open", "In Progress", "Ready for QA", "Done", "Done"])
        return {"key": f"{project}-{100 + i * 50 + n}", "summary": self.SUBJECTS[n], "status": status,
                "open": status != "Done", "priority": rng.choices(["Highest", "High", "Medium", "Low"], [1, 3, 5, 3])[0],
                "assignee": f"Developer {rng.randrange(1, 9)}", "url": "",
                "created": (date.today() - timedelta(rng.randrange(1, 24))).isoformat()}
