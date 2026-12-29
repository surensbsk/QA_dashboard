# QA dashboard

Compares the execution plan (SharePoint Excel) with test run status (qTest folders) and defects (Jira), by agile team and test phase.

## Run it

    python3 -m venv .venv            # Python 3.11 or newer
    .venv/bin/pip install -r requirements.txt
    .venv/bin/python app.py          # http://localhost:8050

Or the Streamlit version, which shows the same data:

    .venv/bin/streamlit run streamlit_app.py    # http://localhost:8501

Its sidebar switches between Overview, qTest execution (every test run) and Jira defects, and holds the team and phase filters.

Both start in demo mode with sample data.

## Connect your data

1. **Workbook.** Upload `QA_Dashboard_Template.xlsx` to SharePoint and give the teams edit access. Its first sheet explains every column, and each row has a Check column. `python app.py --template FILE.xlsx` writes a fresh blank copy. To use a workbook of your own instead, list its headers under `workbook` in `config.yaml`. Set `workbook.source` to the SharePoint link, or to the path of a OneDrive-synced copy.
2. **Credentials.** Copy `.env.example` to `.env` and fill it in. A SharePoint link needs an Entra ID app registration with the Microsoft Graph application permission `Files.Read.All` and admin consent. A local copy does not.
3. Set `mode: live` in `config.yaml` and restart.

### Execution Plan sheet: one row per team and phase

| Column | Notes |
|---|---|
| Team, Planned Tests | required |
| Phase, Start Date, End Date, Owner | without real Excel dates the schedule status is "Unknown" |
| qTest Folder | overrides the team's folder; give each phase its own |

### Team Mapping sheet: one row per agile team

| Column | Notes |
|---|---|
| Team | must match the plan |
| Jira Project | one key, or several separated by commas |
| Jira Team Field | the field that separates teams in a shared project; blank uses `jira.team_field` |
| Jira Team Value | the team's value in that field; required when the project is shared, otherwise the team's Jira query is skipped and reported |
| Jira JQL | optional; replaces the three columns above |
| qTest Project ID | the number in the qTest URL after `/p/` |
| qTest Folder | see below |

A qTest folder can be a path (`Release 1 / Payments / Regression`), a PID (`RL-1`, `CL-3`, `TS-7`), or the qTest link of a cycle or suite. Subfolders are included.

## How numbers are calculated

- **Executed** = passed + failed. Blocked and incomplete runs are not counted as executed.
- **Due** = planned tests spread evenly over Monday to Friday between start and end, up to the end of yesterday. Holidays are not considered.
- **Schedule** compares executed with due, using `thresholds` in `config.yaml`.
- A test run that sits in two plan rows counts once in totals.
- If a qTest folder cannot be read, its plan rows are left out of the totals and listed under "data issues".
- **Defects** are each team's Jira query plus any defect linked in qTest to a run or its latest log. With a phase selected, only linked defects are shown.
- qTest supplies only the latest result per run, so a re-run moves that test to the later date in the chart.

## Before sharing it

Neither version has a login, and both listen only on this machine. To host one for others, put it behind your company sign-in. For the Flask version, also use a production WSGI server with one process.

## Tests

    .venv/bin/python -m pytest -q
