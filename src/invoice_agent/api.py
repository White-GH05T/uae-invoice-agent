"""The web API and the review screen."""

import os
import secrets
from collections import OrderedDict
from collections.abc import Callable
from importlib import resources
from pathlib import Path
from threading import Lock
from typing import Annotated, Any

from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__, chat
from .agent import process, submit
from .approvals import NotAllowed, Reviewer, approve, reject
from .auth import find_reviewer, parse_reviewers
from .llm import Model, OfflineModel, make_model
from .readers import MAX_BYTES, UnreadableDocument
from .store import Store, company_data
from .summary import earlier_rows, rows_from, summarise

MAX_VISITORS = 100
MAX_DEMO_INVOICES = 100
STATIC = Path(str(resources.files("invoice_agent") / "static"))
SAMPLES = Path(str(resources.files("invoice_agent") / "data" / "samples"))


class DemoStores:
    """Each demo visitor gets their own in-memory database, so nobody sees what someone else uploads."""

    def __init__(self) -> None:
        self._stores: OrderedDict[str, Store] = OrderedDict()
        self._lock = Lock()

    def get(self, visitor: str) -> Store:
        with self._lock:
            if visitor not in self._stores:
                store = Store()
                store.seed()
                self._stores[visitor] = store
                if len(self._stores) > MAX_VISITORS:
                    self._stores.popitem(last=False)  # closed by Python once nobody uses it
            self._stores.move_to_end(visitor)
            return self._stores[visitor]

    def peek(self, visitor: str) -> Store | None:
        """Without making a new one, so reading the homepage never pushes out somebody who is working."""
        with self._lock:
            return self._stores.get(visitor)

    def reset(self, visitor: str) -> None:
        with self._lock:
            self._stores.pop(visitor, None)


class Decision(BaseModel):
    note: str = Field("", max_length=1000)


class Attempt(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class ChatMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=4000)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=50)
    invoice_id: str | None = Field(None, max_length=40)


def create_app(*, demo: bool | None = None, model: Model | None = None, store: Store | None = None) -> FastAPI:
    demo = os.environ.get("DEMO") == "1" if demo is None else demo
    people = parse_reviewers(os.environ.get("REVIEWERS", ""))
    if not demo and not people:
        raise RuntimeError("Set REVIEWERS for real use, or DEMO=1 to try it with invented data.")
    the_model = model or make_model()
    demo_stores = DemoStores()
    demo_people = {r["name"]: Reviewer(**r) for r in company_data()["reviewers"]}
    if demo:
        earlier = earlier_rows()
        practice = Store()  # for the invoice on the homepage; nothing is ever saved in it
        practice.seed()
    elif store is None:
        store = Store(os.environ.get("DATABASE", "invoices.db"))
        store.seed()

    app = FastAPI(title="UAE invoice agent", version=__version__)

    @app.middleware("http")
    async def headers(request: Request, call_next: Callable[[Request], Any]) -> Response:
        length = request.headers.get("content-length", "0")
        if length.isdigit() and int(length) > MAX_BYTES + 100_000:
            return Response('{"detail":"The file is larger than 5 MB."}', 413, media_type="application/json")
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        # without this, browsers may keep old pages and styles for days after an update
        kind = "no-store" if request.url.path.startswith("/api/") else "no-cache"
        response.headers.setdefault("Cache-Control", kind)
        if not request.url.path.startswith(("/docs", "/redoc")):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; img-src 'self' data: blob:; frame-ancestors 'self'; base-uri 'none'"
            )
        return response

    def visitor(request: Request, response: Response) -> str:
        known = request.cookies.get("visitor", "")
        if len(known) != 32 or not known.isalnum():
            known = secrets.token_hex(16)
            secure = request.url.scheme == "https"
            response.set_cookie("visitor", known, httponly=True, samesite="lax", secure=secure, max_age=86400)
        return known

    def current_store(who: Annotated[str, Depends(visitor)]) -> Store:
        return demo_stores.get(who) if demo else store  # type: ignore[return-value]

    def reviewer(
        authorization: Annotated[str | None, Header()] = None, x_reviewer: Annotated[str | None, Header()] = None
    ) -> Reviewer:
        found = demo_people.get(x_reviewer or "Aisha") if demo else find_reviewer(people, authorization)
        if not found:
            raise HTTPException(401, "Sign in with your reviewer token.")
        return found

    StoreDep = Annotated[Store, Depends(current_store)]
    Who = Annotated[Reviewer, Depends(reviewer)]

    def load(db: Store, invoice_id: str) -> dict[str, Any]:
        row = db.invoice(invoice_id)
        if not row:
            raise HTTPException(404, "This invoice doesn't exist.")
        return row

    def receive(db: Store, filename: str, data: bytes) -> dict[str, Any]:
        if demo and len(db.invoices()) >= MAX_DEMO_INVOICES:
            raise HTTPException(429, "The demo is full. Start again to clear it.")
        try:
            return load(db, submit(db, the_model, filename, data))
        except UnreadableDocument as err:
            raise HTTPException(422, str(err)) from err

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/api/config")
    def config() -> dict[str, Any]:
        staff = [{"name": p.name, "role": p.role} for p in demo_people.values()] if demo else []
        return {"demo": demo, "model": the_model.name, "reviewers": staff}

    @app.get("/api/me")
    def me(who: Who) -> dict[str, str]:
        return {"name": who.name, "role": who.role}

    @app.get("/api/invoices")
    def invoices(db: StoreDep, who: Who) -> list[dict[str, Any]]:
        keep = ("id", "created_at", "filename", "kind", "route", "status")
        return [
            {
                **{k: row[k] for k in keep},
                "supplier": row["invoice"]["supplier_name"],
                "number": row["invoice"]["invoice_number"],
                "total": row["invoice"]["total"],
                "currency": row["invoice"]["currency"],
                "problems": [c["title"] for c in row["checks"] if c["level"] != "pass"],
            }
            for row in db.invoices()
        ]

    @app.post("/api/invoices", status_code=201)
    def upload(db: StoreDep, who: Who, file: Annotated[UploadFile, File()]) -> dict[str, Any]:
        data = file.file.read(MAX_BYTES + 1)
        return receive(db, Path(file.filename or "invoice").name, data)

    @app.get("/api/invoices/{invoice_id}")
    def invoice(invoice_id: str, db: StoreDep, who: Who) -> dict[str, Any]:
        return load(db, invoice_id)

    @app.post("/api/invoices/{invoice_id}/approve")
    def approve_invoice(invoice_id: str, body: Decision, db: StoreDep, who: Who) -> dict[str, Any]:
        load(db, invoice_id)  # 404 when it doesn't exist
        try:
            approve(db, invoice_id, who, body.note)
        except NotAllowed as err:
            raise HTTPException(409, str(err)) from err
        return load(db, invoice_id)

    @app.post("/api/invoices/{invoice_id}/reject")
    def reject_invoice(invoice_id: str, body: Decision, db: StoreDep, who: Who) -> dict[str, Any]:
        load(db, invoice_id)  # 404 when it doesn't exist
        try:
            reject(db, invoice_id, who, body.note)
        except NotAllowed as err:
            raise HTTPException(409, str(err)) from err
        return load(db, invoice_id)

    @app.get("/api/summary")
    def summary(request: Request, who: Who) -> dict[str, Any]:
        """The dashboard. The demo adds invented weeks to what the visitor checked."""
        if not demo:
            return summarise(rows_from(store), store.today())
        own = demo_stores.peek(request.cookies.get("visitor", ""))
        return summarise(earlier + (rows_from(own) if own else []), practice.today())

    @app.post("/api/chat")
    def ask(body: ChatRequest, db: StoreDep, who: Who) -> StreamingResponse:
        if body.messages[-1].role != "user":
            raise HTTPException(422, "The last message must be a question.")
        words = chat.answer(db, the_model, [m.model_dump() for m in body.messages], body.invoice_id)
        return StreamingResponse(words, media_type="text/plain; charset=utf-8")

    if demo:

        @app.post("/api/try")
        def attempt(body: Attempt) -> dict[str, Any]:
            """Checks the invoice that visitors edit on the homepage. Nothing is saved, and no AI model is used."""
            result = process(practice, OfflineModel(), "invoice.txt", body.text.encode())
            return {
                "route": result.route,
                "checks": [c.model_dump(include={"code", "level", "title", "detail"}) for c in result.checks],
                "ms": result.run["ms"],
            }

        @app.get("/api/samples")
        def samples() -> list[str]:
            return sorted(p.name for p in SAMPLES.iterdir() if p.is_file())

        @app.post("/api/samples/{name}", status_code=201)
        def sample(name: str, db: StoreDep, who: Who) -> dict[str, Any]:
            if name not in samples():
                raise HTTPException(404, "There is no such sample.")
            return receive(db, name, (SAMPLES / name).read_bytes())

        @app.post("/api/reset", status_code=204)
        def reset(known: Annotated[str, Depends(visitor)]) -> None:
            demo_stores.reset(known)

    @app.get("/", include_in_schema=False)
    def home() -> FileResponse:
        """Visitors to the demo start on a page that explains it. Staff go straight to work."""
        return FileResponse(STATIC / ("home.html" if demo else "app.html"))

    @app.get("/app", include_in_schema=False)
    def review_screen() -> FileResponse:
        return FileResponse(STATIC / "app.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
