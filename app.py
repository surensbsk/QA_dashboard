"""QA dashboard. Run: python app.py   (see README.md)"""
import argparse
from pathlib import Path

from flask import Flask, jsonify, request

from qa_dashboard.factory import make_dashboard
from qa_dashboard.template import build_workbook


def create_app(cfg=None):
    dash = make_dashboard(cfg)
    app = Flask(__name__, static_folder="qa_dashboard/static", static_url_path="/static")
    app.dashboard = dash

    @app.get("/")
    def index():
        return app.send_static_file("index.html")

    @app.get("/api/data")
    def data():
        dash.ensure_fresh()
        return jsonify(dash.view(request.args.get("team", ""), request.args.get("phase", "")))

    @app.post("/api/refresh")
    def refresh():
        dash.ensure_fresh(force=True)
        return "", 202

    @app.after_request
    def headers(resp):
        resp.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Cache-Control"] = "no-cache"
        return resp

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="QA dashboard")
    parser.add_argument("--port", type=int, default=8050)
    parser.add_argument("--host", default="127.0.0.1", help="the app has no login; keep the default unless a proxy adds one")
    parser.add_argument("--template", metavar="FILE.xlsx", help="write a blank workbook for teams to fill in and exit")
    args = parser.parse_args()
    if args.template:
        target = Path(args.template)
        if target.exists():
            raise SystemExit(f"{target} already exists; not overwriting it")
        target.write_bytes(build_workbook())
        print(f"Wrote {target}")
    else:
        create_app().run(host=args.host, port=args.port)
