import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


def load_config(path=None):
    load_dotenv(ROOT / ".env")
    cfg = yaml.safe_load(Path(path or ROOT / "config.yaml").read_text())
    if cfg.get("mode") not in ("demo", "live"):
        raise SystemExit("config.yaml: mode must be 'demo' or 'live'")
    if cfg["mode"] == "live":
        needed = ["QTEST_BASE_URL", "QTEST_TOKEN", "JIRA_BASE_URL", "JIRA_TOKEN"]
        wb = cfg["workbook"]
        sources = [wb.get("source"), wb.get("teams_source")]
        if any(str(s or "").startswith("https://") for s in sources):
            needed += ["MS_TENANT_ID", "MS_CLIENT_ID", "MS_CLIENT_SECRET"]
        missing = [k for k in needed if not os.environ.get(k)]
        if not wb.get("source"):
            missing.append("workbook.source (config.yaml)")
        for key in ("QTEST_BASE_URL", "JIRA_BASE_URL"):
            if os.environ.get(key) and not os.environ[key].startswith("https://"):
                raise SystemExit(f"{key} must start with https://")
        if missing:
            raise SystemExit("Live mode needs these settings: " + ", ".join(missing))
    return cfg
