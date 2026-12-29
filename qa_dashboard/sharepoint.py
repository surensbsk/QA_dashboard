"""Fetch the workbook from SharePoint through Microsoft Graph, or read a local copy."""
import base64
import os
from pathlib import Path

from .http import SourceError, call, call_json, make_session

GRAPH = "https://graph.microsoft.com/v1.0"


def share_id(url):
    """Encode a sharing URL the way Graph's /shares endpoint expects."""
    return "u!" + base64.urlsafe_b64encode(url.encode()).decode().rstrip("=")


def fetch_workbook(source):
    if not source.startswith("https://"):
        path = Path(source).expanduser()
        try:
            return path.read_bytes()
        except OSError as exc:
            raise SourceError(f"Workbook: cannot read {path} ({exc.strerror})") from exc

    session = make_session()
    token = call_json(
        session, "POST",
        f"https://login.microsoftonline.com/{os.environ['MS_TENANT_ID']}/oauth2/v2.0/token",
        "Microsoft sign-in",
        data={"client_id": os.environ["MS_CLIENT_ID"],
              "client_secret": os.environ["MS_CLIENT_SECRET"],
              "scope": "https://graph.microsoft.com/.default",
              "grant_type": "client_credentials"})["access_token"]
    # /content redirects to a pre-authenticated URL; requests drops the
    # Authorization header when the host changes, which is what we want.
    return call(session, "GET", f"{GRAPH}/shares/{share_id(source)}/driveItem/content", "SharePoint",
                headers={"Authorization": f"Bearer {token}"}).content
