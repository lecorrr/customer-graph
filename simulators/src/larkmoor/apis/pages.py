"""The addresses that people open in a browser: one plain page for a record, and the documents."""

import json
from html import escape
from typing import Any

from fastapi import APIRouter, Response
from fastapi.responses import HTMLResponse

from larkmoor.apis import jira, salesforce, servicenow
from larkmoor.apis.office import Office, Refused

PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><title>{title}</title>
<style>body{{font:15px/1.5 system-ui;max-width:60rem;margin:2rem auto;padding:0 1rem}}
pre{{background:#f6f7f9;padding:1rem;white-space:pre-wrap}}</style>
<h1>{title}</h1><p>A record of an invented company, as the simulated system keeps it.</p><pre>{record}</pre></html>"""


def shown(title: str, record: Any) -> str:
    text = json.dumps(record, indent=1, ensure_ascii=False, default=str)
    return PAGE.format(title=escape(title), record=escape(text))


def router(office: Office) -> APIRouter:
    api = APIRouter(default_response_class=HTMLResponse)
    missing = Refused(404, {"error": "there is no such record"})

    @api.get("/salesforce/lightning/r/{kind}/{key}/view")
    def salesforce_record(kind: str, key: str) -> str:
        rows = salesforce.Objects(office).tables.get(kind)
        found = next((row for row in rows() if row["Id"] == key), None) if rows else None
        if found is None:
            raise missing
        return shown(f"Salesforce · {kind} · {found.get('Name', key)}", found)

    @api.get("/jira/browse/{key}")
    def jira_issue(key: str) -> str:
        for name, created, version in office.visible(office.world.issues):
            if name == key:
                return shown(f"Jira · {key}", jira.issue_row(office, version, created, None))
        raise missing

    @api.get("/servicenow/{table}.do")
    def servicenow_record(table: str, sys_id: str) -> str:
        rows = servicenow.Tables(office).rows.get(table)
        found = next((row for row in rows() if row["sys_id"]["value"] == sys_id), None) if rows else None
        if found is None:
            raise missing
        return shown(f"ServiceNow · {table}", {name: cell["display_value"] for name, cell in found.items()})

    _add_documents(api, office, missing)
    return api


def _add_documents(api: APIRouter, office: Office, missing: Refused) -> None:
    @api.get("/sites/{site}/{folder}/{name}")
    def document(site: str, folder: str, name: str) -> Response:
        for _, _, version in office.visible(office.world.files):
            file = version.value
            if file and (file.site, file.folder, file.name) == (site, folder, name):
                return Response(file.content(), media_type=file.mime)
        raise missing
