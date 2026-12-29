"""Parse the execution plan and the team mapping out of the Excel workbook."""
import io
import re
from datetime import date, datetime

from openpyxl import load_workbook

from .http import SourceError


def _norm(value):
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


def _text(value):
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return "" if value is None else str(value).strip()


def _date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = _text(value)
    # Only unambiguous text formats: 03/04/2026 could be March or April.
    for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d %b %Y", "%b %d, %Y", "%d-%b-%y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    return None


def _open(data):
    try:
        return load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises many types for a bad file
        raise SourceError("Workbook: the file is not a readable .xlsx workbook") from exc


def _rows(book, sheet_name, columns, required):
    """Return (excel_row_number, {key: raw value}) for each data row."""
    sheet = next((s for s in book.worksheets if _norm(s.title) == _norm(sheet_name)), None)
    if sheet is None:
        raise SourceError(f"Workbook: no sheet named '{sheet_name}' (found: {', '.join(book.sheetnames)})")
    aliases = {k: [_norm(a) for a in names] for k, names in columns.items()}
    positions, out, best_missing = None, [], required
    for number, row in enumerate(sheet.iter_rows(values_only=True), 1):
        if positions is None:
            # The header may sit below a title, so look through the first 20 rows.
            headers = [_norm(c) for c in row]
            found = {}
            for key, names in aliases.items():
                hit = next((n for n in names if n and n in headers), None)
                if hit:
                    found[key] = headers.index(hit)
            missing = [k for k in required if k not in found]
            if not missing:
                positions = found
            elif len(missing) < len(best_missing):
                best_missing = missing
            if positions is None and number >= 20:
                break
            continue
        record = {k: row[i] if i < len(row) else None for k, i in positions.items()}
        if any(_text(v) for v in record.values()):
            out.append((number, record))
    if positions is None:
        wanted = "; ".join(f"{k} ({' / '.join(columns[k])})" for k in best_missing)
        raise SourceError(f"Workbook sheet '{sheet_name}': missing column(s) {wanted}. "
                          "Add your header names in config.yaml")
    return out


def parse_teams(data, wb_cfg):
    teams, warnings = {}, []
    for number, r in _rows(_open(data), wb_cfg["teams_sheet"], wb_cfg["teams_columns"], ["team"]):
        name = _text(r["team"])
        if not name:
            continue
        if _norm(name) in teams:
            warnings.append(f"{wb_cfg['teams_sheet']} row {number}: team '{name}' is listed twice; first row used")
            continue
        teams[_norm(name)] = {"team": name, **{
            k: _text(r.get(k)) for k in
            ("jira_project", "jira_team_field", "jira_team", "jira_jql", "qtest_project", "qtest_folder", "lead")}}
    _flag_shared_projects(teams.values())
    return teams, warnings


def _flag_shared_projects(teams):
    """Without a team value, a team in a shared project would pick up the other teams' defects."""
    users = {}
    for team in teams:
        if not team["jira_jql"]:
            for key in {k.strip().upper() for k in team["jira_project"].split(",") if k.strip()}:
                users.setdefault(key, []).append(team)
    for key, sharing in users.items():
        if len(sharing) > 1:
            for team in sharing:
                if not team["jira_team"]:
                    team["jira_error"] = f"it shares Jira project {key} with other teams; add its Jira Team Value"


def parse_plan(data, wb_cfg, teams):
    plan, warnings, last_team = [], [], ""
    sheet = wb_cfg["plan_sheet"]
    for number, r in _rows(_open(data), sheet, wb_cfg["plan_columns"], ["team", "planned"]):
        name = _text(r["team"]) or last_team   # merged Team cells only fill the first row
        last_team = name
        where = f"{sheet} row {number}"
        if _norm(name) in ("total", "grandtotal", ""):
            continue
        mapped = teams.get(_norm(name))
        if not mapped:
            warnings.append(f"{where}: team '{name}' is not in the team mapping, so its defects are not queried")
        raw = _text(r["planned"]).replace(",", "")
        try:
            planned = int(float(raw)) if raw else 0
        except ValueError:
            planned = 0
        if not raw or planned < 0 or (planned == 0 and raw.strip("0.")):
            warnings.append(f"{where}: planned tests '{raw}' is not a valid number, counted as 0")
            planned = 0
        start, end = _date(r.get("start")), _date(r.get("end"))
        if not start or not end:
            warnings.append(f"{where}: start or end date missing or ambiguous, so schedule status is unknown")
        elif end < start:
            warnings.append(f"{where}: end date is before the start date, so schedule status is unknown")
            start = end = None
        mapped = mapped or {}
        plan.append({
            "id": number, "team": mapped.get("team") or name, "phase": _text(r.get("phase")) or "Unspecified",
            "planned": planned, "start": start, "end": end,
            "owner": _text(r.get("owner")) or mapped.get("lead", ""),
            "qtest_project": mapped.get("qtest_project", ""),
            "qtest_folder": _text(r.get("qtest_folder")) or mapped.get("qtest_folder", "")})
    seen = {}
    for row in plan:
        key = (_norm(row["team"]), row["qtest_folder"].lower())
        if row["qtest_folder"] and key in seen:
            warnings.append(f"{sheet} row {row['id']}: same qTest folder as row {seen[key]}, so both phases show the same test runs")
        seen.setdefault(key, row["id"])
    if not plan:
        warnings.append(f"{sheet}: no plan rows found")
    return plan, warnings
