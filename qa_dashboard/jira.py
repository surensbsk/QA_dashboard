"""Jira search for Cloud (/rest/api/3/search/jql) and Data Center (/rest/api/2/search)."""
import re

from .http import SourceError, call_json, make_session

FIELDS = ["summary", "status", "priority", "assignee", "created", "issuetype", "resolutiondate"]


def quote(value):
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def field_name(name):
    """Plain names and cf[123] go in as they are; anything else must be quoted in JQL."""
    name = name.strip()
    return name if re.fullmatch(r"[A-Za-z]+|cf\[\d+\]", name) else quote(name.strip('"'))


def team_jql(team, cfg):
    """Build the defect query for one row of the team mapping; None if it is not mapped to Jira."""
    if team["jira_jql"]:
        # ORDER BY is not allowed inside parentheses, and the order is irrelevant here.
        jql = re.split(r"\border\s+by\b", team["jira_jql"], flags=re.I)[0].strip()
        parts = [f"({jql})"]
    elif team["jira_project"]:
        keys = [quote(k.strip()) for k in team["jira_project"].split(",") if k.strip()]
        parts = [f"project in ({', '.join(keys)})",
                 f"issuetype in ({', '.join(quote(t) for t in cfg['issue_types'])})"]
        if team["jira_team"]:
            field = field_name(team.get("jira_team_field") or cfg["team_field"])
            values = [quote(v.strip()) for v in team["jira_team"].split(";") if v.strip()]
            parts.append(f"{field} in ({', '.join(values)})")
    else:
        return None
    if cfg.get("extra_jql"):
        parts.append(f"({cfg['extra_jql']})")
    return " AND ".join(parts)


class Jira:
    def __init__(self, base_url, email, token):
        self.base, self.cloud = base_url.rstrip("/"), bool(email)
        self.session = make_session()
        if self.cloud:
            self.session.auth = (email, token)
        else:
            self.session.headers["Authorization"] = f"Bearer {token}"

    def search(self, jql):
        issues, cursor = [], None
        while True:
            body = {"jql": jql, "fields": FIELDS, "maxResults": 100}
            if self.cloud:
                if cursor:
                    body["nextPageToken"] = cursor
                data = call_json(self.session, "POST", f"{self.base}/rest/api/3/search/jql", "Jira", json=body)
                cursor = data.get("nextPageToken")
                done = not cursor
            else:
                body["startAt"] = len(issues)
                data = call_json(self.session, "POST", f"{self.base}/rest/api/2/search", "Jira", json=body)
                done = not data["issues"] or len(issues) + len(data["issues"]) >= data["total"]
            issues += [self._issue(x) for x in data["issues"]]
            if done:
                return issues

    def by_keys(self, keys):
        """Fetch issues by key. One unknown key fails a whole query, so split until it is isolated."""
        keys, found, missing = sorted(keys), [], []
        batches = [keys[i:i + 100] for i in range(0, len(keys), 100)]
        while batches:
            batch = batches.pop()
            try:
                found += self.search(f"key in ({', '.join(quote(k) for k in batch)})")
            except SourceError as exc:
                if exc.status != 400:
                    raise
                if len(batch) == 1:
                    missing += batch
                else:
                    mid = len(batch) // 2
                    batches += [batch[:mid], batch[mid:]]
        # An issue that was moved comes back under its new key, so report by absence too.
        missing += [k for k in keys if k not in {i["key"] for i in found} and k not in missing]
        return found, missing

    def _issue(self, x):
        f = x["fields"]
        status = f.get("status") or {}
        return {"key": x["key"], "summary": f.get("summary") or "", "status": status.get("name", "Unknown"),
                "open": (status.get("statusCategory") or {}).get("key") != "done",
                "priority": (f.get("priority") or {}).get("name") or "None",
                "assignee": (f.get("assignee") or {}).get("displayName") or "Unassigned",
                "created": (f.get("created") or "")[:10], "url": f"{self.base}/browse/{x['key']}"}
