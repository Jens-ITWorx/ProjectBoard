"""In-memory Gitea issue API served through httpx.MockTransport."""
import json
import re
import httpx
from projectboard.issue_sync import GiteaIssues

BASE = "https://git.example"


class FakeGitea:
    def __init__(self):
        self.issues = {}
        self.labels = {}
        self.comments = {}
        self.comment_ids = 0
        self.writes = []
        self.fail = None
        self.knows_itself = True

    def add_issue(self, title, body="", state="open", labels=(), login="someone"):
        number = len(self.issues) + 1
        self.issues[number] = {"number": number, "title": title, "body": body, "state": state, "pull_request": None,
                               "user": {"login": login},
                               "labels": [self.label(name) for name in labels]}
        return self.issues[number]

    def label(self, name):
        if name not in self.labels:
            self.labels[name] = {"id": len(self.labels) + 1, "name": name}
        return self.labels[name]

    def status(self, number):
        return [label["name"] for label in self.issues[number]["labels"] if label["name"].startswith("status/")]

    def handler(self, request):
        if self.fail and self.fail(request):
            return httpx.Response(500, json={"message": "unavailable"})
        assert request.headers["Authorization"] == "token issue-token"
        path = request.url.path
        if path == "/api/v1/user":
            return httpx.Response(200, json={"login": "bot"}) if self.knows_itself else httpx.Response(403, json={})
        match = re.fullmatch(r"/api/v1/repos/owner/repo(/.*)", path)
        if match is None:
            return httpx.Response(404, json={})
        rest, method = match.group(1), request.method
        body = json.loads(request.content) if request.content else None
        if method != "GET":
            self.writes.append((method, rest, body))
        def page(rows):
            num, size = int(request.url.params.get("page", 1)), int(request.url.params.get("limit", 50))
            return rows[(num - 1) * size:num * size]

        if rest == "/labels":
            if method == "GET":
                return httpx.Response(200, json=page(list(self.labels.values())))
            return httpx.Response(201, json=self.label(body["name"]))
        if rest == "/issues":
            if method == "GET":
                q = request.url.params.get("q")
                rows = [i for i in self.issues.values() if not q or q in i["body"] or q in i["title"]]
                page, limit = int(request.url.params.get("page", 1)), int(request.url.params["limit"])
                return httpx.Response(200, json=rows[(page - 1) * limit:page * limit])
            issue = self.add_issue(body["title"], body["body"], login="bot")
            by_id = {label["id"]: label for label in self.labels.values()}
            issue["labels"] = [by_id[i] for i in body.get("labels", [])]
            return httpx.Response(201, json=issue)
        if rest == "/issues/comments":
            return httpx.Response(200, json=page([c for rows in self.comments.values() for c in rows]))
        match = re.fullmatch(r"/issues/(\d+)(/.*)?", rest)
        number, tail = int(match.group(1)), match.group(2) or ""
        if number not in self.issues:
            return httpx.Response(404, json={})
        issue = self.issues[number]
        if tail == "":
            if method == "PATCH":
                issue.update(body)
            return httpx.Response(200, json=issue)
        if tail == "/labels":
            by_id = {label["id"]: label for label in self.labels.values()}
            issue["labels"] += [by_id[i] for i in body["labels"] if by_id[i] not in issue["labels"]]
            return httpx.Response(200, json=issue["labels"])
        if tail.startswith("/labels/"):
            label_id = int(tail.rsplit("/", 1)[1])
            issue["labels"] = [label for label in issue["labels"] if label["id"] != label_id]
            return httpx.Response(204)
        if tail == "/comments":
            rows = self.comments.setdefault(number, [])
            if method == "GET":
                return httpx.Response(200, json=page(rows))
            rows.append(self.make_comment(number, body["body"], "bot"))
            return httpx.Response(201, json=rows[-1])
        return httpx.Response(404, json={})

    def make_comment(self, number, body, login):
        self.comment_ids += 1
        return {"id": self.comment_ids, "body": body, "user": {"login": login}, "created_at": "2026-12-09T12:00:00Z",
                "issue_url": f"{BASE}/api/v1/repos/owner/repo/issues/{number}"}

    def client(self, monkeypatch):
        monkeypatch.setenv("GITEA_BASE_URL", BASE)
        monkeypatch.setenv("GITEA_ISSUE_TOKEN", "issue-token")
        return GiteaIssues(client=httpx.Client(transport=httpx.MockTransport(self.handler)))
