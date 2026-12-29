"""Create the dashboard service for the configured mode. Shared by the Flask and Streamlit apps."""
from .config import load_config
from .demo import DemoJira, DemoQTest, sample_workbook
from .service import Dashboard


def make_dashboard(cfg=None):
    cfg = cfg or load_config()
    if cfg["mode"] != "demo":
        return Dashboard(cfg)
    # The sample workbook uses the default layout and a single file.
    cfg["workbook"].update(plan_sheet="Execution Plan", teams_sheet="Team Mapping", teams_source="")
    return Dashboard(cfg, load=lambda _: sample_workbook(), qtest=DemoQTest(), jira=DemoJira())
