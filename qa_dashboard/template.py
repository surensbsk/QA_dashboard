"""Build the Excel workbook teams fill in on SharePoint. The demo uses the same builder."""
import io

from openpyxl import Workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Protection, Side
from openpyxl.worksheet.datavalidation import DataValidation

LAST = 300   # last row prepared for input
TEAM_COLUMNS = [("Team", 22), ("Jira Project", 14), ("Jira Team Field", 18), ("Jira Team Value", 22), ("Jira JQL", 34),
                ("qTest Project ID", 17), ("qTest Folder", 36), ("QA Lead", 20), ("Check", 40)]
PLAN_COLUMNS = [("Team", 22), ("Phase", 18), ("Planned Tests", 14), ("Start Date", 13), ("End Date", 13),
                ("qTest Folder", 42), ("Owner", 20), ("Check", 40)]
MAP = f"'Team Mapping'!$A$2:$A${LAST}"
TEAM_CHECK = (
    '=IF(COUNTA(A{r}:H{r})=0,"",IF(A{r}="","Add Team",IF(COUNTIF($A$2:$A${n},A{r})>1,"Team is listed twice",'
    'IF(AND(B{r}="",E{r}=""),"Add Jira Project",'
    'IF(AND(D{r}="",E{r}="",COUNTIF($B$2:$B${n},B{r})>1),"Shared Jira project: add Jira Team Value",'
    'IF(F{r}="","Add qTest Project ID","OK"))))))')
PLAN_CHECK = (
    '=IF(COUNTA(A{r}:G{r})=0,"",IF(A{r}="","Add Team",IF(COUNTIF(' + MAP + ',A{r})=0,"Team is not in Team Mapping",'
    'IF(NOT(ISNUMBER(C{r})),"Add Planned Tests",IF(OR(NOT(ISNUMBER(D{r})),NOT(ISNUMBER(E{r}))),"Add Start and End Date",'
    'IF(E{r}<D{r},"End Date is before Start Date",'
    'IF(AND(F{r}="",COUNTIF($A$2:$A${n},A{r})>1),"Add the qTest Folder for this phase",'
    'IF(AND(F{r}="",INDEX(\'Team Mapping\'!$G$2:$G${n},MATCH(A{r},' + MAP + ',0))=""),"Add qTest Folder","OK"))))))))')

GUIDE = [
    ("h1", "QA dashboard input"),
    ("", "The dashboard reads this workbook. Changes appear after its next refresh."),
    ("", "Fill in the white cells. The Check column shows what is missing; every row you use should say OK."),
    ("h2", "1. Team Mapping: one row per agile team"),
    ("row", "Team", "The agile team's name. The Execution Plan picks from this list."),
    ("row", "Jira Project", "The project key, e.g. SHOP. Separate several keys with commas."),
    ("row", "Jira Team Field", "The Jira field that tells teams in a shared project apart, e.g. component or labels. Blank uses the dashboard's default."),
    ("row", "Jira Team Value", "Your team's value in that field. Required when another team uses the same project. Separate several values with semicolons."),
    ("row", "Jira JQL", "Optional. Your own defect filter, used instead of the three Jira columns above."),
    ("row", "qTest Project ID", "The number after /p/ in the qTest address."),
    ("row", "qTest Folder", "The folder with your test runs, as a path, or a PID such as CL-3. Subfolders are included."),
    ("row", "QA Lead", "Optional. Shown as owner when a plan row has none."),
    ("h2", "2. Execution Plan: one row per team and test phase"),
    ("row", "Planned Tests", "How many tests the team plans to run in the phase."),
    ("row", "Start Date, End Date", "Used to work out how many tests are due each working day."),
    ("row", "qTest Folder", "The folder for this phase. Required when a team has more than one phase; otherwise blank uses the team's folder."),
    ("h2", "Example: two teams sharing one Jira project"),
    ("table", "Team", "Jira Project", "Jira Team Field", "Jira Team Value", "qTest Project ID", "qTest Folder"),
    ("table", "Checkout", "SHOP", "component", "Checkout", "1001", "Release 1 / Checkout"),
    ("table", "Catalog", "SHOP", "component", "Catalog", "1001", "Release 1 / Catalog"),
    ("h2", "Good to know"),
    ("", "Do not rename the sheets or column headers. They are locked, without a password, to prevent accidents."),
    ("", "To remove a team or phase, clear its cells. Empty rows are ignored."),
    ("", "If the Jira field is Atlassian's own Team field, enter the team's ID, because Jira cannot filter that field by name."),
]
HEAD_FILL, HEAD_FONT = PatternFill("solid", fgColor="1F3A5F"), Font(bold=True, color="FFFFFF")
LINE = Border(*[Side(style="thin", color="D9D9D9")] * 4)


def _guide(sheet):
    sheet.sheet_view.showGridLines = False
    for col, width in zip("ABCDEF", (22, 16, 18, 18, 18, 30)):
        sheet.column_dimensions[col].width = width
    header = True
    for number, (kind, *cells) in enumerate(GUIDE, 1):
        for i, text in enumerate(cells, 1):
            cell = sheet.cell(number, i, text)
            cell.alignment = Alignment(wrap_text=kind == "row", vertical="top")
            if kind == "table":
                cell.border = LINE
                if header:
                    cell.fill, cell.font = HEAD_FILL, HEAD_FONT
        if kind == "table":
            header = False
        elif kind == "row":
            sheet.cell(number, 1).font = Font(bold=True)
            sheet.merge_cells(start_row=number, end_row=number, start_column=2, end_column=6)
            sheet.row_dimensions[number].height = 32 if len(cells[1]) > 95 else 17
        elif kind:
            sheet.cell(number, 1).font = Font(bold=True, size=16 if kind == "h1" else 12)
            sheet.row_dimensions[number].height = 28
            sheet.cell(number, 1).alignment = Alignment(vertical="center")


def _input_sheet(sheet, columns, rows, check):
    for i, (title, width) in enumerate(columns, 1):
        cell = sheet.cell(1, i, title)
        cell.fill, cell.font, cell.alignment = HEAD_FILL, HEAD_FONT, Alignment(vertical="center")
        sheet.column_dimensions[cell.column_letter].width = width
    sheet.row_dimensions[1].height = 24
    sheet.freeze_panes = "B2"
    last_col = len(columns)
    for r in range(2, LAST + 1):
        values = rows[r - 2] if r - 2 < len(rows) else []
        for i in range(1, last_col):
            cell = sheet.cell(r, i, values[i - 1] if i <= len(values) and values[i - 1] != "" else None)
            cell.border, cell.protection = LINE, Protection(locked=False)
        cell = sheet.cell(r, last_col, check.format(r=r, n=LAST))
        cell.border, cell.fill = LINE, PatternFill("solid", fgColor="F2F2F2")
    letter = sheet.cell(1, last_col).column_letter
    area = f"{letter}2:{letter}{LAST}"
    sheet.conditional_formatting.add(area, FormulaRule([f'{letter}2="OK"'], font=Font(color="1E7B34"), stopIfTrue=True))
    sheet.conditional_formatting.add(area, FormulaRule([f'{letter}2<>""'], font=Font(color="9C0006", bold=True),
                                                       fill=PatternFill("solid", bgColor="FFC7CE")))
    p = sheet.protection
    p.sheet, p.formatColumns, p.formatRows, p.formatCells = True, False, False, False   # False = allowed


def _validate(sheet, area, message, **kwargs):
    rule = DataValidation(allow_blank=True, **kwargs)
    rule.showErrorMessage, rule.errorTitle, rule.error = True, "Check this value", message
    sheet.add_data_validation(rule)
    rule.add(area)
    return rule


def build_workbook(teams=(), plan=()):
    book = Workbook()
    guide = book.active
    guide.title = "How to fill in"
    mapping, plan_sheet = book.create_sheet("Team Mapping"), book.create_sheet("Execution Plan")
    _guide(guide)
    _input_sheet(mapping, TEAM_COLUMNS, list(teams), TEAM_CHECK)
    _input_sheet(plan_sheet, PLAN_COLUMNS, list(plan), PLAN_CHECK)

    fields = _validate(mapping, f"C2:C{LAST}", "", type="list", formula1='"component,labels"')
    fields.showErrorMessage = False    # suggestions only; custom field names are fine
    _validate(mapping, f"F2:F{LAST}", "Enter the numeric qTest project ID.", type="whole", operator="greaterThan", formula1="0")
    # List up to the last filled team, so gaps left by cleared rows do no harm.
    _validate(plan_sheet, f"A2:A{LAST}", "Pick a team from the Team Mapping sheet.", type="list",
              formula1=f"OFFSET('Team Mapping'!$A$2,0,0,IFERROR(MATCH(\"zzzzzz\",{MAP}),1),1)")
    _validate(plan_sheet, f"C2:C{LAST}", "Enter a whole number, 0 or more.", type="whole", operator="greaterThanOrEqual", formula1="0")
    _validate(plan_sheet, f"D2:E{LAST}", "Enter a date.", type="date", operator="greaterThan", formula1="DATE(2020,1,1)")
    for r in range(2, LAST + 1):
        plan_sheet.cell(r, 4).number_format = plan_sheet.cell(r, 5).number_format = "yyyy-mm-dd"
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
