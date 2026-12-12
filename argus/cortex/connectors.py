"""Read-only adapter registry. Endpoints come exclusively from trusted configuration."""

import asyncio
import json
import os

import httpx

adapters = {}


def adapter(kind):
    def register(fn):
        adapters[kind] = fn
        return fn

    return register


@adapter("jira")
def jira(term):
    return (
        "/rest/api/3/search/jql",
        {
            "jql": f'summary ~ "{term}" ORDER BY updated DESC',
            "fields": "summary",
            "maxResults": 5,
        },
        lambda data: ((x["key"], x["fields"]["summary"]) for x in data["issues"]),
    )


async def retrieve(client, slot, name, src, term, credential):
    try:
        async with asyncio.timeout(src.timeout), slot:
            if src.kind == "sample":
                rows = [
                    (str(i), t)
                    for i, t in enumerate(src.titles)
                    if term.casefold() in t.casefold()
                ]
            else:
                token = os.environ.get(credential)
                if not token:
                    return None
                post = src.kind in ("powerbi", "databricks")
                path, params, extract = (
                    analytics(src, term) if post else adapters[src.kind](term)
                )
                async with client.stream(
                    "POST" if post else "GET",
                    src.endpoint + path,
                    params=None if post else params,
                    json=params if post else None,
                    headers={
                        "Authorization": src.scheme + " " + token,
                        "Accept": "application/json",
                    },
                ) as resp:
                    resp.raise_for_status()
                    raw = bytearray()
                    async for chunk in resp.aiter_bytes():
                        raw.extend(chunk)
                        if len(raw) > 1000000:
                            return None
                    rows = list(extract(json.loads(raw)))
            if any(
                not isinstance(title, str)
                or not title
                or not isinstance(key, (str, int))
                for key, title in rows
            ):
                return None
            return [
                {"source": name, "id": str(key)[:180], "title": title[:300]}
                for key, title in rows[:5]
            ]
    except (
        TimeoutError,
        httpx.HTTPError,
        ValueError,
        KeyError,
        AttributeError,
        TypeError,
        IndexError,
    ):
        return None


def fields(array, key, title):
    return lambda data: ((row[key], row[title]) for row in data[array])


@adapter("outlook")
def outlook(term):
    return (
        "/v1.0/me/messages",
        {"$search": f'"subject:{term}"', "$select": "id,subject", "$top": 5},
        fields("value", "id", "subject"),
    )


@adapter("confluence")
def confluence(term):
    return (
        "/wiki/rest/api/content/search",
        {"cql": f'type=page AND title ~ "{term}"', "limit": 5},
        fields("results", "id", "title"),
    )


@adapter("salesforce")
def salesforce(term):
    return (
        "/services/data/v60.0/query",
        {
            "q": f"SELECT Id, Name FROM Account WHERE Name LIKE '%{term}%' ORDER BY Name LIMIT 5"
        },
        fields("records", "Id", "Name"),
    )


@adapter("dynamics")
def dynamics(term):
    return (
        "/api/data/v9.2/accounts",
        {"$select": "accountid,name", "$filter": f"contains(name,'{term}')", "$top": 5},
        fields("value", "accountid", "name"),
    )


@adapter("plugin")
def plugin(term):
    return "/v1/search", {"term": term, "limit": 5}, fields("items", "id", "title")


def sql_rows(data):
    meta = data["manifest"]
    rows = data["result"]["data_array"]
    if (
        data["status"]["state"] != "SUCCEEDED"
        or meta.get("truncated")
        or meta["total_chunk_count"] != 1
        or meta["total_row_count"] != len(rows)
        or not all(isinstance(row, list) and len(row) == 2 for row in rows)
    ):
        raise ValueError()
    return rows


def analytics(src, term):
    if src.kind == "databricks":
        return (
            "/api/2.0/sql/statements",
            dict(
                statement=src.statement,
                warehouse_id=src.warehouse,
                wait_timeout="5s",
                on_wait_timeout="CANCEL",
                parameters=[dict(name="term", value=term, type="STRING")],
            ),
            sql_rows,
        )

    def extract(data):
        (result,) = data["results"]
        (table,) = result["tables"]
        if any("error" in obj for obj in (data, result, table)):
            raise ValueError()
        return [
            (r["[id]"], r["[title]"])
            for r in table.get("rows", [])
            if term.casefold() in r["[title]"].casefold()
        ]

    return (
        f"/v1.0/myorg/datasets/{src.dataset}/executeQueries",
        {"queries": [{"query": src.statement}]},
        extract,
    )
