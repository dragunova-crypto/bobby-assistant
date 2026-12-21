"""core/api_bobby.py — эндпоинты Боби для server.py.

Подключение (2 строки в server.py):
    from core.api_bobby import router as bobby_router
    app.include_router(bobby_router)
"""
from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(prefix="/bobby")


class ChatReq(BaseModel):
    user_id: str
    message: str | None = None
    text: str | None = None      # фронтенд (bobby.html) шлёт поле text
    channel: str = "web"  # web | tg


@router.post("/chat")
async def bobby_chat(req: ChatReq):
    from agents.bobby.router import handle
    resp = handle(req.user_id, req.message or req.text or "", channel=req.channel)
    resp["reply"] = resp.get("text", "")   # фронтенд (bobby.html) читает поле reply
    return resp


@router.post("/index")
async def bobby_index():
    from core import rag_index
    return {"status": "indexed", "chunks": rag_index.index_kb()}


@router.get("/stats")
async def bobby_stats():
    from core import rag_index
    return rag_index.stats()


@router.get("/memory")
async def bobby_memory(user_id: str):
    from core import memory
    rec = memory.load(user_id)
    return {"facts": rec["facts"], "history_count": len(rec["history"]),
            "role": rec["role"]}


@router.post("/reset")
async def bobby_reset(user_id: str):
    from core import memory
    memory.reset_context(user_id)
    return {"status": "reset"}


@router.get("/applicants")
async def bobby_applicants():
    from core import memory
    return {"applicants": memory.list_applicants()}
