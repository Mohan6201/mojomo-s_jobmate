import base64
import hashlib
from html.parser import HTMLParser
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from starlette.staticfiles import StaticFiles

from .auth import require_owner


class InlineScripts(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.inline = False
        self.hashes = set()

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.inline = "src" not in dict(attrs)

    def handle_endtag(self, tag):
        if tag == "script":
            self.inline = False

    def handle_data(self, data):
        if self.inline:
            digest = base64.b64encode(hashlib.sha256(data.encode("utf-8")).digest()).decode("ascii")
            self.hashes.add(f"'sha256-{digest}'")


def mount_workspace(app, directory):
    directory = Path(directory)
    index = directory / "index.html"
    if not index.is_file():
        return

    scripts = InlineScripts()
    scripts.feed(index.read_text(encoding="utf-8"))
    scripts.close()
    policy = (
        "default-src 'none'; script-src 'self' " + " ".join(sorted(scripts.hashes)) + "; "
        "style-src 'self'; connect-src 'self' ws: wss:; img-src 'self' data:; "
        "form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
    )

    @app.get("/workspace/", include_in_schema=False)
    def dashboard(request: Request):
        try:
            require_owner(request)
        except HTTPException as exc:
            if exc.status_code != 401:
                raise
            return RedirectResponse("/", status_code=303, headers={"Cache-Control": "no-store"})
        return FileResponse(index, headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": policy,
        })

    app.mount("/workspace/_next", StaticFiles(directory=directory / "_next"), name="workspace-assets")
    if (directory / "images").is_dir():
        app.mount("/workspace/images", StaticFiles(directory=directory / "images"), name="workspace-images")
