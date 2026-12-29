"""Shared HTTP session: timeouts, retry on throttling, readable errors."""
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


class SourceError(Exception):
    """A data source failed; the message is safe to show on the dashboard."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def make_session():
    session = requests.Session()
    # POST is included because the only POSTs made are Jira searches and token requests.
    retry = Retry(total=4, backoff_factor=1, status_forcelist=(429, 502, 503, 504),
                  allowed_methods=("GET", "POST"), respect_retry_after_header=True,
                  raise_on_status=False)
    session.mount("https://", HTTPAdapter(max_retries=retry, pool_maxsize=16))
    return session


def call(session, method, url, source, **kwargs):
    try:
        resp = session.request(method, url, timeout=(10, 60), **kwargs)
    except requests.RequestException as exc:
        raise SourceError(f"{source}: cannot connect ({type(exc).__name__})") from exc
    if resp.ok:
        return resp
    hint = {401: "authentication failed, check the credentials in .env",
            403: "access denied, check the account's permissions",
            404: "not found, or the account cannot see it",
            429: "rate limited, try again later"}.get(resp.status_code, "")
    if not hint:
        try:
            body = resp.json()
            hint = "; ".join(body.get("errorMessages") or []) or str(body.get("message") or "")
        except (ValueError, AttributeError):
            pass
    raise SourceError(f"{source}: HTTP {resp.status_code} {hint[:300]}".strip(), resp.status_code)


def call_json(*args, **kwargs):
    resp = call(*args, **kwargs)
    try:
        return resp.json()
    except ValueError as exc:
        raise SourceError(f"{args[3]}: returned a non-JSON page (wrong URL or an SSO login page?)") from exc
