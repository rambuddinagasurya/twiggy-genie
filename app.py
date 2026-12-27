import asyncio
import contextlib
import json
import logging
import os
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from twiggy import agent, mcp_server
from twiggy.ordering import STATES, OrderError
from twiggy.store import Store

store = Store()
mcp = mcp_server.build(store)
mcp_app = mcp.streamable_http_app()
sessions: dict[str, dict] = {}


async def simulator():
    while True:
        await asyncio.sleep(float(os.environ.get("TICK_SECONDS", 20)))
        for o in list(store.orders.values()):
            if o.status in STATES[:-1]:
                store.advance(o.id)


@contextlib.asynccontextmanager
async def lifespan(_):
    async with mcp.session_manager.run():
        task = asyncio.create_task(simulator())
        yield
        task.cancel()


app = FastAPI(title="Twiggy Genie", lifespan=lifespan)


@app.exception_handler(OrderError)
async def order_error(_, e):
    return JSONResponse({"error": str(e)}, status_code=400)


def current(authorization: str = Header("")):
    user = store.user_for(authorization.removeprefix("Bearer ").strip())
    if not user:
        raise HTTPException(401, "invalid token")
    return user


@app.get("/")
def home():
    return FileResponse(Path(__file__).parent / "static" / "index.html")


@app.get("/health")
def health():
    return {"ok": True, "data": store.source, "restaurants": len(store.restaurants), "dishes": len(store.dishes)}


@app.post("/api/eval/token")
def eval_token(profile: dict):
    return {"token": store.new_token(store.create_user(profile))}


@app.post("/api/signup")
def signup(body: dict):
    email, password = str(body.get("email", "")).strip().lower(), str(body.get("password", ""))
    if "@" not in email or len(password) < 8:
        raise OrderError("enter an email and a password of 8 or more characters")
    return {"token": store.new_token(store.create_user(body, email, password))}


@app.post("/api/login")
def login(body: dict):
    uid = store.login(str(body.get("email", "")).strip().lower(), str(body.get("password", "")))
    return {"token": store.new_token(uid)}


@app.get("/api/profile")
def profile(user=Depends(current)):
    return store.raw_profile(user.user_id)


@app.put("/api/profile")
def set_profile(body: dict, user=Depends(current)):
    store.update_profile(user.user_id, body)
    return store.raw_profile(user.user_id)


@app.get("/api/state")
def state(user=Depends(current)):
    orders = [{"id": o.id, "status": o.status, "total": o.total}
              for o in store.orders.values() if o.user_id == user.user_id]
    return {"cart": mcp.cart_out(user).model_dump(), "orders": orders[-5:]}


@app.post("/api/chat")
async def chat(body: dict, request: Request, user=Depends(current)):
    if not os.environ.get("LLM_API_KEY"):
        raise HTTPException(503, "LLM_API_KEY is not set on the server")
    token = request.headers["authorization"].removeprefix("Bearer ").strip()
    url = f"http://127.0.0.1:{os.environ.get('PORT', 8000)}/mcp"

    async def events():
        session = sessions.setdefault(user.user_id, {})
        try:
            async for e in agent.chat(str(body.get("message", ""))[:1000], session, token, url):
                yield f"data: {json.dumps(e)}\n\n"
        except Exception:
            logging.exception("chat failed")
            sessions.pop(user.user_id, None)
            yield f"data: {json.dumps({'type': 'reply', 'text': 'Something went wrong. Please try again.'})}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")


app.mount("/", mcp_app)
