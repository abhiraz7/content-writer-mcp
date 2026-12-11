"""Access to bugignore/question-factory and the live site.

Reads come from a local checkout (QF_DIR). Writes go through the GitHub Contents API, one
file per commit, and dropping a file into pending-notes/ or pending-questions/ is what
triggers the existing GitHub Action that creates the WordPress draft.

QF_DRY_RUN=1 writes into ./_outbox instead of GitHub.
"""

from __future__ import annotations

import base64
import html
import json
import os
import subprocess
import time
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
SITE = "https://examnotespdf.in"
API = "https://api.github.com/repos/bugignore/question-factory/contents"


class PipelineError(RuntimeError):
    """A failure the model should see as a plain message."""


def qf_dir() -> Path:
    return Path(os.environ.get("QF_DIR") or HERE.parent / "question-factory")


def dry_run() -> bool:
    return os.environ.get("QF_DRY_RUN") == "1"


_last_pull = 0.0


def refresh() -> None:
    """Pull the deployed server's checkout (QF_AUTO_PULL=1) at most once a minute.
    A developer's own checkout is never touched."""
    global _last_pull
    if os.environ.get("QF_AUTO_PULL") != "1" or time.time() - _last_pull < 60:
        return
    subprocess.run(["git", "-C", str(qf_dir()), "pull", "--rebase", "--autostash", "-q"],
                   capture_output=True, timeout=60)
    _last_pull = time.time()


def brief(command: str, **args) -> dict:
    """Run brief.js (question-factory's own prompt code)."""
    r = subprocess.run(
        ["node", str(HERE / "brief.js"), command],
        input=json.dumps(args), capture_output=True, text=True, encoding="utf-8", timeout=120,
        env={**os.environ, "QF_DIR": str(qf_dir())},
    )
    if r.returncode:
        raise PipelineError(f"could not build the brief: {r.stderr.strip()[-400:]}")
    return json.loads(r.stdout)


_cache: dict[str, tuple[float, object]] = {}


def _cached(key: str, make, seconds: int = 600):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < seconds:
        return hit[1]
    value = make()
    _cache[key] = (time.time(), value)
    return value


def _site_get(path: str, **params) -> httpx.Response:
    return httpx.get(SITE + path, params=params, timeout=30, headers={"User-Agent": "content-writer-mcp"})


def terms(taxonomy: str) -> list[dict]:
    """Live WordPress terms (id, name, slug, parent), falling back to the repo snapshot."""
    def load():
        try:
            r = _site_get(f"/wp-json/wp/v2/{taxonomy}", per_page=100, _fields="id,name,slug,parent")
            r.raise_for_status()
            found = r.json()
        except (httpx.HTTPError, ValueError):
            snapshot = json.loads((qf_dir() / f"shared/data/{taxonomy}-taxonomy.json").read_text(encoding="utf-8"))
            found = snapshot["terms"] if isinstance(snapshot, dict) else snapshot
        return [{**t, "name": html.unescape(t["name"])} for t in found]

    return _cached(f"terms:{taxonomy}", load)


def published_links() -> set[str]:
    """Paths of every published note, used to reject invented internal links."""
    def load():
        links, page, pages = set(), 1, 1
        while page <= pages:
            r = _site_get("/wp-json/wp/v2/free_notes", per_page=100, page=page, _fields="link")
            r.raise_for_status()
            pages = int(r.headers.get("X-WP-TotalPages", 1))
            links |= {httpx.URL(p["link"]).path for p in r.json()}
            page += 1
        return links

    return _cached("links", load)


def page_exists(path: str) -> bool:
    return _cached(f"head:{path}", lambda: _site_get(path).status_code == 200)


def _token() -> str:
    token = os.environ.get("GIT_KB_TOKEN", "").strip()
    if token:
        return token
    r = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=10)
    if r.returncode or not r.stdout.strip():
        raise PipelineError("no GitHub token: set GIT_KB_TOKEN (contents read/write on bugignore/question-factory)")
    return r.stdout.strip()


# files written by this process that the checkout has not pulled yet
submitted: dict[str, str] = {}


def create(path: str, content: str) -> None:
    """Create a new file in question-factory. Never overwrites."""
    if path in submitted or (qf_dir() / path).exists():
        raise PipelineError(f"{path} already exists - pick a different slug or topic")
    if dry_run():
        target = HERE / "_outbox" / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
    else:
        headers = {"Authorization": f"Bearer {_token()}", "Accept": "application/vnd.github+json"}
        r = httpx.put(f"{API}/{path}", headers=headers, timeout=30, json={
            "message": f"content-writer-mcp: submit {path}",
            "content": base64.b64encode(content.encode("utf-8")).decode("ascii"),
        })
        if r.status_code != 201:
            reason = {401: "token invalid or expired", 403: "token has no write access",
                      404: "token has no write access", 422: "that file already exists"}
            raise PipelineError(f"GitHub rejected {path}: {reason.get(r.status_code, r.text[:200])}")
    submitted[path] = content


def files(folder: str, suffix: str) -> dict[str, str]:
    """name -> content of every file in a repo folder, including ones just submitted."""
    found = {}
    root = qf_dir() / folder
    if root.is_dir():
        for f in root.glob(f"*{suffix}"):
            if f.name != "index.json" and not f.name.endswith(".result.json"):
                found[f.name] = f.read_text(encoding="utf-8-sig", errors="replace")
    for path, content in submitted.items():
        if path.startswith(folder + "/") and path.endswith(suffix):
            found[path.rsplit("/", 1)[1]] = content
    return found
