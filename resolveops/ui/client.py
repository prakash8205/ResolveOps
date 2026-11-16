"""Thin HTTP client the Streamlit UI uses. The UI never touches the database or the model directly:
every action goes through the API, so the API's role and project checks always apply."""
from __future__ import annotations

from dataclasses import dataclass

import httpx

from resolveops.config import get_settings


@dataclass
class ApiError(Exception):
    status: int
    code: str
    message: str

    def __str__(self) -> str:
        return f"{self.status} {self.code}: {self.message}"


class ApiClient:
    def __init__(self, token: str | None = None, base_url: str | None = None) -> None:
        self.base = (base_url or get_settings().api.base_url).rstrip("/") + "/api/v1"
        self.token = token
        self.http = httpx.Client(timeout=180)

    def _call(self, method: str, path: str, **kw):
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        try:
            r = self.http.request(method, self.base + path, headers=headers, **kw)
        except httpx.HTTPError as e:
            raise ApiError(0, "API_UNREACHABLE", f"cannot reach the API at {self.base} ({type(e).__name__})") from e
        if r.status_code >= 400:
            try:
                d = r.json().get("detail")
            except ValueError:
                d = r.text
            if isinstance(d, dict):
                raise ApiError(r.status_code, d.get("code", "ERROR"), d.get("message", str(d)))
            if isinstance(d, list):          # FastAPI validation errors
                raise ApiError(r.status_code, "INVALID_REQUEST", "; ".join(x.get("msg", "") for x in d))
            raise ApiError(r.status_code, "ERROR", str(d))
        return r.json()

    def login(self, username: str, password: str) -> dict:
        out = self._call("POST", "/login", json={"username": username, "password": password})
        self.token = out["access_token"]
        return out

    def me(self) -> dict:
        return self._call("GET", "/me")

    def ask(self, question: str, task: str | None = None, conversation_id: str | None = None) -> dict:
        return self._call("POST", "/ask", json={"question": question, "task": task, "conversation_id": conversation_id})

    def bugs(self, **params) -> dict:
        return self._call("GET", "/bugs", params={k: v for k, v in params.items() if v not in (None, "", "All")})

    def bug(self, work_item_id: int) -> dict:
        return self._call("GET", f"/bugs/{work_item_id}")

    def approvals(self, status: str | None = None) -> dict:
        return self._call("GET", "/approvals", params={"status": status} if status else None)

    def propose(self, body: dict) -> dict:
        return self._call("POST", "/approvals", json=body)

    def decide(self, approval_id: str, decision: str, reason: str) -> dict:
        return self._call("POST", f"/approvals/{approval_id}/decision", json={"decision": decision, "reason": reason})

    def daily(self, project: str, day: str | None = None, summary: bool = False) -> dict:
        params = {"project": project, "summary": str(summary).lower()}
        if day:
            params["date"] = day
        return self._call("GET", "/report/daily", params=params)
