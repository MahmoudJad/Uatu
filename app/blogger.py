"""Blogger API v3: OAuth refresh + draft creation."""
import httpx
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials

API = "https://www.googleapis.com/blogger/v3"
SCOPE = "https://www.googleapis.com/auth/blogger"


class BloggerAuthError(Exception):
    pass


class Blogger:
    def __init__(self, blog_id, client_id, client_secret, refresh_token):
        creds = Credentials(None, refresh_token=refresh_token, client_id=client_id,
                            client_secret=client_secret, token_uri="https://oauth2.googleapis.com/token",
                            scopes=[SCOPE])
        try:
            creds.refresh(Request())
        except RefreshError as e:
            raise BloggerAuthError(
                f"Google refused the refresh token ({e}). If the OAuth consent screen is in 'Testing', "
                "tokens expire after 7 days: set it to 'In production' and rerun scripts/get_refresh_token.py."
            ) from e
        self.blog_id = blog_id
        self.http = httpx.Client(base_url=f"{API}/blogs/{blog_id}", timeout=30,
                                 headers={"Authorization": f"Bearer {creds.token}"})

    def _req(self, method, path, **kw):
        r = self.http.request(method, path, **kw)
        if r.status_code in (401, 403):
            raise BloggerAuthError(f"Blogger {r.status_code}: {r.text[:300]}")
        r.raise_for_status()
        return r.json()

    def existing_titles(self) -> list[str]:
        data = self._req("GET", "/posts", params=[
            ("status", "draft"), ("status", "live"), ("status", "scheduled"),
            ("view", "ADMIN"), ("fetchBodies", "false"), ("maxResults", "100")])
        return [p["title"] for p in data.get("items", [])]

    def insert_draft(self, title: str, content: str, labels: list[str]) -> tuple[str, str]:
        post = self._req("POST", "/posts", params={"isDraft": "true"},
                         json={"kind": "blogger#post", "title": title, "content": content, "labels": labels})
        edit_url = f"https://www.blogger.com/blog/post/edit/{self.blog_id}/{post['id']}"
        return post["id"], edit_url
