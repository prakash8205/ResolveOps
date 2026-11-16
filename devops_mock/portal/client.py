"""Tiny REST client the portal uses to talk to the mock ADO API (same calls a real ADO client makes)."""
from __future__ import annotations

import base64

import httpx

from devops_mock.settings import get_mock_settings

API = "7.1"
COMMENTS_API = "7.1-preview.4"


class PortalClient:
    def __init__(self) -> None:
        s = get_mock_settings()
        pat = s.portal_pat.get_secret_value()
        if not pat:
            raise RuntimeError("DEVOPS_MOCK_PORTAL_PAT missing in .env (run scripts/setup/init_local_secrets.py)")
        self.base = f"http://{s.host}:{s.port}/{s.org}"
        token = base64.b64encode(f":{pat}".encode()).decode()
        self.http = httpx.Client(timeout=15, headers={"Authorization": f"Basic {token}"})

    def _check(self, r: httpx.Response) -> dict:
        if r.status_code >= 400:
            try:
                msg = r.json().get("message", r.text)
            except Exception:
                msg = r.text
            raise RuntimeError(f"HTTP {r.status_code}: {msg}")
        return r.json()

    def projects(self) -> list[str]:
        return [p["name"] for p in self._check(self.http.get(f"{self.base}/_apis/projects",
                                                             params={"api-version": API}))["value"]]

    def identities(self) -> list[dict]:
        root = self.base.rsplit("/", 1)[0]
        return self._check(self.http.get(f"{root}/_mock/identities"))["value"]

    def wiql(self, project: str, query: str) -> list[int]:
        r = self.http.post(f"{self.base}/{project}/_apis/wit/wiql", params={"api-version": API}, json={"query": query})
        return [w["id"] for w in self._check(r)["workItems"]]

    def items(self, project: str, ids: list[int]) -> list[dict]:
        out = []
        for i in range(0, len(ids), 200):
            r = self.http.get(f"{self.base}/{project}/_apis/wit/workitems",
                              params={"api-version": API, "ids": ",".join(map(str, ids[i:i + 200]))})
            out += self._check(r)["value"]
        return out

    def item(self, project: str, wid: int) -> dict:
        return self._check(self.http.get(f"{self.base}/{project}/_apis/wit/workitems/{wid}",
                                         params={"api-version": API, "$expand": "all"}))

    def updates(self, project: str, wid: int) -> list[dict]:
        return self._check(self.http.get(f"{self.base}/{project}/_apis/wit/workitems/{wid}/updates",
                                         params={"api-version": API}))["value"]

    def comments(self, project: str, wid: int) -> list[dict]:
        return self._check(self.http.get(f"{self.base}/{project}/_apis/wit/workItems/{wid}/comments",
                                         params={"api-version": COMMENTS_API}))["comments"]

    def add_comment(self, project: str, wid: int, text: str) -> dict:
        return self._check(self.http.post(f"{self.base}/{project}/_apis/wit/workItems/{wid}/comments",
                                          params={"api-version": COMMENTS_API}, json={"text": text}))

    def patch(self, project: str, wid: int, fields: dict, rev: int) -> dict:
        ops = [{"op": "test", "path": "/rev", "value": rev}] + \
              [{"op": "add", "path": f"/fields/{k}", "value": v} for k, v in fields.items()]
        return self._check(self.http.patch(f"{self.base}/{project}/_apis/wit/workitems/{wid}",
                                           params={"api-version": API}, json=ops,
                                           headers={"Content-Type": "application/json-patch+json"}))

    def create(self, project: str, fields: dict) -> dict:
        ops = [{"op": "add", "path": f"/fields/{k}", "value": v} for k, v in fields.items() if v not in (None, "")]
        return self._check(self.http.post(f"{self.base}/{project}/_apis/wit/workitems/$Bug",
                                          params={"api-version": API}, json=ops,
                                          headers={"Content-Type": "application/json-patch+json"}))
