import base64
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import jwt
import pytest
from fastapi.testclient import TestClient

from larkmoor.apis import Office, create_app
from larkmoor.apis.entra import API_CLIENT_ID
from larkmoor.apis.office import CLIENT_ID, CLIENT_SECRET, TENANT
from larkmoor.world import build_world
from larkmoor.world.span import NOW

Row = dict[str, Any]
BASIC = {"Authorization": "Basic " + base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()}
CREDENTIALS = {"grant_type": "client_credentials", "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET}


@pytest.fixture
def office() -> Office:
    return Office(build_world())


@pytest.fixture
def api(office: Office) -> Iterator[TestClient]:
    with TestClient(create_app(office)) as client:
        yield client


def bearer(api: TestClient, path: str, **extra: str) -> dict[str, str]:
    answer = api.post(path, data={**CREDENTIALS, **extra})
    assert answer.status_code == 200
    return {"Authorization": f"Bearer {answer.json()['access_token']}"}


def salesforce(api: TestClient, soql: str) -> list[Row]:
    headers = bearer(api, "/salesforce/services/oauth2/token")
    answer = api.get("/salesforce/services/data/v66.0/queryAll", params={"q": soql}, headers=headers).json()
    rows = list(answer["records"])
    while not answer["done"]:
        answer = api.get("/salesforce" + answer["nextRecordsUrl"], headers=headers).json()
        rows += answer["records"]
    assert len(rows) == answer["totalSize"]
    return rows


def graph(api: TestClient) -> dict[str, str]:
    path = f"/graph/{TENANT}/oauth2/v2.0/token"
    return bearer(api, path, scope="https://graph.microsoft.com/.default")


def read_delta(api: TestClient, url: str, headers: dict[str, str]) -> tuple[list[Row], str]:
    rows: list[Row] = []
    while True:
        answer = api.get(url, headers=headers).json()
        rows += answer["value"]
        if "@odata.deltaLink" in answer:
            return rows, answer["@odata.deltaLink"]
        url = answer["@odata.nextLink"]


@pytest.mark.parametrize(
    "path",
    [
        "/salesforce/services/data/v66.0/queryAll?q=SELECT Id FROM Account",
        "/jira/rest/api/3/myself",
        "/servicenow/api/now/table/customer_account",
        "/clari/v4/export/jobs/1",
        "/graph/v1.0/users/delta",
    ],
)
def test_every_system_wants_a_sign_in(api: TestClient, path: str) -> None:
    assert api.get(path).status_code == 401


def test_salesforce_pages_and_filters_by_change_time(api: TestClient) -> None:
    shares = salesforce(api, "SELECT Id, OpportunityId, UserOrGroupId FROM OpportunityShare ORDER BY Id")
    assert len(shares) > 200
    assert len({row["Id"] for row in shares}) == len(shares)
    recent = salesforce(
        api,
        "SELECT Id, SystemModstamp FROM Opportunity WHERE SystemModstamp >= 2026-11-01T00:00:00Z ORDER BY Id",
    )
    assert recent
    assert all(row["SystemModstamp"] >= "2026-11-01" for row in recent)


def test_salesforce_names_an_unknown_field(api: TestClient) -> None:
    headers = bearer(api, "/salesforce/services/oauth2/token")
    path = "/salesforce/services/data/v66.0/queryAll"
    answer = api.get(path, params={"q": "SELECT Id, Mood FROM Account"}, headers=headers)
    assert (answer.status_code, answer.json()[0]["errorCode"]) == (400, "INVALID_FIELD")


def test_salesforce_keeps_deleted_records_visible(api: TestClient, office: Office) -> None:
    twin = next(t for t in office.world.opportunities if t.versions[-1].value is None)
    office.move_to(max(office.now, twin.versions[-1].at + timedelta(minutes=1)))
    rows = salesforce(api, "SELECT Id, IsDeleted FROM Opportunity ORDER BY Id")
    assert [row["IsDeleted"] for row in rows if row["Id"] == twin.key] == [True]


def test_jira_reads_times_in_the_zone_of_the_user(api: TestClient, office: Office) -> None:
    issue = max((t for t in office.world.issues if t.at(NOW)), key=lambda t: t.at(NOW).at)  # type: ignore[union-attr]
    changed = issue.at(NOW).at  # type: ignore[union-attr]
    assert api.get("/jira/rest/api/3/myself", headers=BASIC).json()["timeZone"] == "Europe/Oslo"

    def keys(since: str) -> list[str]:
        jql = f'project in (POL, BIL, CLM, PRT, ANL) AND updated >= "{since}" ORDER BY updated ASC, key ASC'
        answer = api.get("/jira/rest/api/3/search/jql", params={"jql": jql}, headers=BASIC)
        return [row["key"] for row in answer.json()["issues"]]

    # Oslo is ahead of UTC, so the UTC time taken for Oslo time finds the issue, an hour later does not.
    assert issue.key in keys(f"{changed:%Y/%m/%d %H:%M}")
    assert issue.key not in keys(f"{changed + timedelta(hours=3):%Y/%m/%d %H:%M}")


def test_jira_pages_with_tokens(api: TestClient) -> None:
    seen: list[str] = []
    params: dict[str, Any] = {"jql": "project in (POL, BIL) ORDER BY updated ASC, key ASC", "maxResults": 7}
    while True:
        answer = api.get("/jira/rest/api/3/search/jql", params=params, headers=BASIC).json()
        seen += [row["key"] for row in answer["issues"]]
        if answer["isLast"]:
            break
        params["nextPageToken"] = answer["nextPageToken"]
    assert len(seen) == len(set(seen)) > 14


def test_servicenow_gives_text_and_alternatives(api: TestClient) -> None:
    headers = bearer(api, "/servicenow/oauth_token.do")

    def cases(query: str) -> list[Row]:
        params = {"sysparm_query": query, "sysparm_display_value": "all"}
        path = "/servicenow/api/now/table/sn_customerservice_case"
        return list(api.get(path, params=params, headers=headers).json()["result"])

    rows = cases("ORDERBYsys_updated_on^ORDERBYsys_id")
    assert rows[0]["priority"]["value"] in ("1", "2", "3", "4")
    assert rows[0]["priority"]["display_value"].startswith(rows[0]["priority"]["value"])
    middle = rows[len(rows) // 2]
    at, key = middle["sys_updated_on"]["value"], middle["sys_id"]["value"]
    after = cases(f"sys_updated_on>{at}^NQsys_updated_on={at}^sys_id>{key}^ORDERBYsys_updated_on^ORDERBYsys_id")
    assert [row["number"] for row in after] == [row["number"] for row in rows[len(rows) // 2 + 1 :]]


def test_clari_makes_the_caller_wait(api: TestClient) -> None:
    key = {"apikey": CLIENT_SECRET}
    body = {"timePeriod": "2026_Q4", "typesToExport": ["forecast"], "includeHistorical": True}
    job = api.post("/clari/v4/export/forecast/renewals", json=body, headers=key).json()["jobId"]
    assert api.get(f"/clari/v4/export/jobs/{job}/results", headers=key).status_code == 404
    states = [api.get(f"/clari/v4/export/jobs/{job}", headers=key).json()["job"]["status"] for _ in range(3)]
    assert states == ["SCHEDULED", "STARTED", "DONE"]
    assert len(api.get(f"/clari/v4/export/jobs/{job}/results", headers=key).json()["entries"]) > 100


def test_a_mailbox_shows_only_its_own_mail_and_then_only_news(api: TestClient, office: Office) -> None:
    headers = graph(api)
    manager = office.world.customers[0].success_manager
    url = f"/graph/v1.0/users/{manager.oid}/mailFolders/sentitems/messages/delta"
    sent, link = read_delta(api, url, headers)
    assert {row["from"]["emailAddress"]["address"] for row in sent} == {manager.email}
    assert read_delta(api, link, headers)[0] == []
    office.move_to(NOW + timedelta(days=30))
    assert api.get(link, headers=headers).status_code == 401  # a token lasts an hour
    news, _ = read_delta(api, link, graph(api))
    assert news
    assert not {row["id"] for row in news} & {row["id"] for row in sent}


def test_a_changed_permission_shows_only_to_those_who_ask_for_it(api: TestClient, office: Office) -> None:
    shared = next(t for t in office.world.files if len(t.versions) > 1 and t.versions[1].at <= NOW + timedelta(days=45))
    start, change = shared.created_at, shared.versions[1].at
    office.now = max(start, change - timedelta(minutes=1))
    headers = graph(api)
    file = shared.versions[0].value
    assert file is not None
    sites = api.get("/graph/v1.0/sites?search=*", headers=headers).json()["value"]
    site = next(row["id"] for row in sites if row["displayName"] == file.site)
    drive = api.get(f"/graph/v1.0/sites/{site}/drives", headers=headers).json()["value"][0]["id"]
    _, link = read_delta(api, f"/graph/v1.0/drives/{drive}/root/delta", headers)
    office.now = change + timedelta(minutes=1)
    headers = graph(api)
    assert shared.key not in [row["id"] for row in read_delta(api, link, headers)[0]]
    asking = {**headers, "Prefer": "deltashowremovedasdeleted, deltashowsharingchanges"}
    found = [row for row in read_delta(api, link, asking)[0] if row["id"] == shared.key]
    assert found[0]["@microsoft.graph.sharedChanged"] == "True"
    granted = api.get(f"/graph/v1.0/drives/{drive}/items/{shared.key}/permissions", headers=headers).json()
    names = [row["grantedToV2"]["group"]["displayName"] for row in granted["value"]]
    assert "Support" in names


def test_the_identity_provider_signs_what_entra_would(api: TestClient, office: Office) -> None:
    person = office.world.staff[0]
    token = api.post(f"/entra/{TENANT}/dev/token", json={"email": person.email}).json()["access_token"]
    where = api.get(f"/entra/{TENANT}/v2.0/.well-known/openid-configuration").json()
    key = jwt.PyJWKSet.from_dict(api.get(where["jwks_uri"]).json()).keys[0]
    claims = jwt.decode(token, key, algorithms=["RS256"], audience=API_CLIENT_ID, issuer=where["issuer"])
    assert (claims["oid"], len(claims["groups"])) == (person.oid, len(person.groups))


def test_faults_come_when_ordered(api: TestClient) -> None:
    api.post("/control/faults", json={"throttle_every": 2, "fail_every": 0})
    codes = [api.get("/jira/rest/api/3/myself", headers=BASIC).status_code for _ in range(4)]
    assert sorted(codes) == [200, 200, 429, 429]


def test_the_clock_does_not_go_back(api: TestClient) -> None:
    answer = api.post("/control/clock", json={"now": "2020-01-01T00:00:00Z"})
    assert answer.status_code == 400
    assert "only moves forward" in answer.json()["error"]
