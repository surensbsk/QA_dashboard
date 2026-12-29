"""qTest Manager API v3: resolve folders, read test runs and their linked defects."""
import re

from .http import SourceError, call_json, make_session

JIRA_KEY = re.compile(r"\b[A-Z][A-Z0-9_]+-\d+\b")
PREFIX = {"RL": "release", "CL": "test-cycle", "TS": "test-suite"}
URL_OBJECT = {"4": "test-cycle", "2": "test-suite"}   # from web_url in the qTest API docs


def _key(name):
    return re.sub(r"\s+", " ", str(name)).strip().lower()


class QTest:
    PAGE = 500

    def __init__(self, base_url, token):
        self.base = base_url.rstrip("/")
        self.session = make_session()
        token = token if token.lower().startswith("bearer ") else f"Bearer {token}"
        self.session.headers.update({"Authorization": token, "Accept": "application/json"})
        self._children = {}

    def _get(self, project, path, **params):
        return call_json(self.session, "GET", f"{self.base}/api/v3/projects/{project}/{path}",
                         "qTest", params=params)

    def children(self, project, kind, parent_id):
        """Folders directly inside a container, as (kind, id, pid, name)."""
        cache_key = (project, kind, parent_id)
        if cache_key not in self._children:
            out = []
            if kind == "root":
                out += [("release", x) for x in self._get(project, "releases", includeClosed="true")]
            if kind != "test-suite":
                for child in ("test-cycle", "test-suite"):
                    out += [(child, x) for x in
                            self._get(project, child + "s", parentId=parent_id, parentType=kind)]
            self._children[cache_key] = [(k, x["id"], x.get("pid", ""), x["name"]) for k, x in out]
        return self._children[cache_key]

    def resolve(self, project, ref):
        """Turn a folder reference into (type, id).

        Accepts a path ("Release 1 / Regression / Suite A"), a PID (RL-1, CL-3, TS-7),
        a qTest URL of a cycle or suite, or an explicit "test-cycle:462378".
        """
        ref = ref.strip()
        if ref.lower().startswith("http"):
            obj, ident = re.search(r"[?&#]object=(\d+)", ref), re.search(r"[?&#]id=(\d+)", ref)
            if obj and ident and obj[1] in URL_OBJECT:
                return URL_OBJECT[obj[1]], int(ident[1])
            raise SourceError("qTest: folder link must point to a test cycle or suite; use the folder path instead")
        m = re.fullmatch(r"(release|test-cycle|test-suite):(\d+)", ref.lower())
        if m:
            return m[1], int(m[2])
        m = re.fullmatch(r"(RL|CL|TS)-\d+", ref.upper())
        if m:
            queue = [("root", 0)]
            while queue:
                for kind, ident, pid, _ in self.children(project, *queue.pop(0)):
                    if pid.upper() == m[0] and kind == PREFIX[m[1]]:
                        return kind, ident
                    if kind != "test-suite":
                        queue.append((kind, ident))
            raise SourceError(f"qTest: {ref} not found in project {project}")

        here = ("root", 0)
        for part in [p for p in re.split(r"\s*[/\\>]\s*", ref) if p]:
            matches = [c for c in self.children(project, *here) if _key(c[3]) == _key(part)]
            if not matches:
                raise SourceError(f"qTest: folder '{part}' not found (path '{ref}', project {project})")
            if len(matches) > 1:
                raise SourceError(f"qTest: more than one folder named '{part}' in '{ref}'; use its PID")
            here = matches[0][:2]
        if here[0] == "root":
            raise SourceError("qTest: empty folder path")
        return here

    def test_runs(self, project, folder):
        kind, ident = self.resolve(project, folder)
        runs, page = [], 1
        while True:
            data = self._get(project, "test-runs", parentId=ident, parentType=kind,
                             expand="descendants", page=page, pageSize=self.PAGE)
            items = data.get("items") or []
            runs += [self._run(project, x) for x in items]
            if not items or len(runs) >= data.get("total", 0):
                break
            page += 1
        self._attach_defects(project, runs)
        return runs

    @staticmethod
    def _run(project, x):
        log = x.get("latest_test_log") or {}
        status = log.get("status")
        if isinstance(status, dict):
            status = status.get("name")
        if not status:
            prop = next((p for p in x.get("properties") or [] if p.get("field_name") == "Status"), {})
            status = prop.get("field_value_name") or "Unexecuted"
        return {"project": str(project), "id": x["id"], "pid": x.get("pid", ""), "name": x.get("name", ""),
                "status": status, "log_id": log.get("id"),
                "executed_at": log.get("exe_end_date") if log else None, "defects": []}

    def _attach_defects(self, project, runs):
        """Defects can be linked to the run itself or to its latest execution log."""
        for kind, field in (("test-runs", "id"), ("test-logs", "log_id")):
            by_id = {r[field]: r for r in runs if r[field]}
            ids = list(by_id)
            for i in range(0, len(ids), 50):
                for box in self._get(project, "linked-artifacts", type=kind, ids=ids[i:i + 50]):
                    run = by_id.get(box.get("id"))
                    for obj in box.get("objects") or []:
                        key = JIRA_KEY.search(str(obj.get("pid") or ""))
                        # Skip qTest's own objects (test cases, requirements, ...).
                        if run and key and not re.match(r"(TC|TR|TL|RQ|DF)-", key[0]) \
                                and key[0] not in run["defects"]:
                            run["defects"].append(key[0])
