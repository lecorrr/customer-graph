"""Walks through a running system from outside: who gets in, who sees what, and does the graph answer?

    python scripts/smoke.py http://localhost:8000 --company http://localhost:8900

Uses the invented company to sign people in, so it is for the demo and the pipeline, not for a
system with real people."""

import argparse
import sys
from typing import Any

import httpx2

# Sees contracts, forecasts and prices.
SALES = "rupert.nakata@larkmoor.example"
# Sees cases, and neither contracts nor prices.
SUPPORT = "imogen.sandoval@larkmoor.example"


class NotAsExpected(Exception):
    pass


def expect(what: str, holds: bool) -> None:
    if not holds:
        raise NotAsExpected(what)
    print(f"ok   {what}")


def walk(api: httpx2.Client, company: httpx2.Client) -> None:
    expect("the API is ready", api.get("/readyz").status_code == 200)
    expect("nobody gets in without a token", api.get("/v1/customers").status_code == 401)
    refused = api.get("/v1/customers", headers={"Authorization": "Bearer made.up.token"})
    expect("a made-up token is refused", refused.status_code == 401)

    sign_in = httpx2.URL(_json(api, "/v1/sign-in", {})["authorization_endpoint"])
    sales, support = _signed_in(company, sign_in, SALES), _signed_in(company, sign_in, SUPPORT)
    customers = _json(api, "/v1/customers", sales)
    expect(f"sales sees {len(customers)} customers", len(customers) > 10)
    first = customers[0]["id"]
    expect("a customer has a brief", bool(_json(api, f"/v1/customers/{first}", sales)))
    expect("and a picture with nodes", bool(_json(api, f"/v1/customers/{first}/graph", sales)["nodes"]))
    unknown = api.get("/v1/customers/there-is-none", headers=sales)
    expect("an unknown customer is not found", unknown.status_code == 404)

    ten = [f"/v1/customers/{customer['id']}" for customer in customers[:10]]
    expect("sales sees the contracts", all(_contracts(_json(api, path, sales)) for path in ten))
    expect("support sees the customers without them", not any(_contracts(_json(api, path, support)) for path in ten))
    found = _json(api, "/v1/search?q=notice%20period", sales)
    expect("the search finds passages", bool(found))


def _contracts(brief: dict[str, Any]) -> list[str]:
    return [record for record in brief["links"] if record.startswith("Contract/")]


def _signed_in(company: httpx2.Client, page: httpx2.URL, email: str) -> dict[str, str]:
    """The invented company gives scripts a token beside its sign-in page. The token names the
    address it was asked at, so the request carries the page's name, which may not resolve here."""
    path = page.path.removesuffix("/oauth2/v2.0/authorize") + "/dev/token"
    answer = company.post(path, json={"email": email}, headers={"Host": page.netloc.decode()})
    answer.raise_for_status()
    return {"Authorization": f"Bearer {answer.json()['access_token']}"}


def _json(api: httpx2.Client, path: str, person: dict[str, str]) -> Any:
    answer = api.get(path, headers=person)
    if answer.status_code != 200:
        raise NotAsExpected(f"{path} answers {answer.status_code}: {answer.text[:200]}")
    return answer.json()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("api", help="address of the API")
    parser.add_argument("--company", default="http://localhost:8900", help="address of the invented company")
    chosen = parser.parse_args()
    try:
        with httpx2.Client(base_url=chosen.api, timeout=30) as api, httpx2.Client(base_url=chosen.company) as company:
            walk(api, company)
    except (NotAsExpected, httpx2.HTTPError) as e:
        print(f"FAIL {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
