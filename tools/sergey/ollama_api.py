import base64
import io
from pathlib import Path

import requests
from fastapi import FastAPI, File, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from PIL import Image

OLLAMA_URL = "http://localhost:11434/api/chat"
MODEL = "qwen2.5vl:3b"

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _call_ollama(messages: list[dict], stream: bool = False) -> str:
    payload = {
        "model": MODEL,
        "messages": messages,
        "stream": stream,
    }
    resp = requests.post(OLLAMA_URL, json=payload, timeout=120)
    resp.raise_for_status()
    result = resp.json()
    return result["message"]["content"]


@app.post("/analyzetext")
async def analyze_text(body: dict):
    text = body.get("text", "").strip()
    if not text:
        return JSONResponse(status_code=400, content={"error": "Поле 'text' обязательно"})

    prompt = body.get("prompt", "Проанализируй текст и верни структурированный результат на русском языке.")

    messages = [
        {"role": "system", "content": "Ты — помощник для анализа текстов. Отвечай на русском языке."},
        {"role": "user", "content": f"{prompt}\n\nТекст:\n{text}"},
    ]

    reply = _call_ollama(messages)
    return {"result": reply}


@app.post("/analyzeimage")
async def analyze_image(file: UploadFile = File(...), prompt: str = "Опиши, что изображено на этом изображении."):
    try:
        contents = await file.read()
        # Валидация: пытаемся открыть как изображение
        Image.open(io.BytesIO(contents)).verify()
    except Exception:
        return JSONResponse(
            status_code=400,
            content={"error": "Невозможно прочитать файл как изображение"},
        )

    b64_image = base64.b64encode(contents).decode("utf-8")

    messages = [
        {
            "role": "user",
            "content": prompt,
            "images": [b64_image],
        },
    ]

    reply = _call_ollama(messages)
    return {"result": reply}
