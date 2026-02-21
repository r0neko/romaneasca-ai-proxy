import asyncio
import json
import logging
import time
import uuid
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("proxy")

app = FastAPI(title="Claude Code OpenAI Proxy")

CLAUDE_CLI = "claude"

# we gonna return some models but we will use claude's models anyways for them
MODEL_MAP: dict[str, str] = {
    "gpt-4": "opus",
    "gpt-4o": "sonnet",
    "gpt-4o-mini": "haiku",
    "gpt-3.5-turbo": "haiku",
    "claude-opus": "opus",
    "claude-sonnet": "sonnet",
    "claude-haiku": "haiku",
}

AVAILABLE_MODELS = [
    {"id": "claude-opus", "object": "model", "created": 1700000000, "owned_by": "romaneasca-ai-proxy"},
    {"id": "claude-sonnet", "object": "model", "created": 1700000000, "owned_by": "romaneasca-ai-proxy"},
    {"id": "claude-haiku", "object": "model", "created": 1700000000, "owned_by": "romaneasca-ai-proxy"},
    {"id": "gpt-4", "object": "model", "created": 1700000000, "owned_by": "romaneasca-ai-proxy"},
    {"id": "gpt-4o", "object": "model", "created": 1700000000, "owned_by": "romaneasca-ai-proxy"},
    {"id": "gpt-4o-mini", "object": "model", "created": 1700000000, "owned_by": "romaneasca-ai-proxy"},
    {"id": "gpt-3.5-turbo", "object": "model", "created": 1700000000, "owned_by": "romaneasca-ai-proxy"},
]


def _resolve_model(model: str) -> str:
    return MODEL_MAP.get(model, model)


def _messages_to_prompt(messages: list[dict]) -> tuple[Optional[str], str]:
    """Convert OpenAI messages array into (system_prompt, user_prompt) for the CLI."""
    system_parts: list[str] = []
    conversation_parts: list[str] = []

    for msg in messages:
        role = msg.get("role", "user")
        content = msg.get("content", "")
        if isinstance(content, list):
            # Handle content blocks (text / image_url etc.)
            content = "\n".join(
                block.get("text", "") for block in content if block.get("type") == "text"
            )
        if role == "system":
            system_parts.append(content)
        elif role == "assistant":
            conversation_parts.append(f"[assistant]\n{content}")
        else:
            conversation_parts.append(content)

    system_prompt = "\n\n".join(system_parts) if system_parts else None
    user_prompt = "\n\n".join(conversation_parts)
    return system_prompt, user_prompt


def _build_cmd(model: str, system_prompt: Optional[str], max_tokens: Optional[int], streaming: bool) -> list[str]:
    cmd = [CLAUDE_CLI, "-p"]
    cmd += ["--model", _resolve_model(model)]

    if system_prompt:
        cmd += ["--system-prompt", system_prompt]

    if max_tokens:
        # claude CLI doesn't have a max-tokens flag; we just let it run.
        pass

    if streaming:
        cmd += ["--output-format", "stream-json", "--verbose", "--include-partial-messages"]
    else:
        cmd += ["--output-format", "json"]

    return cmd


def _make_chat_id() -> str:
    return f"chatcmpl-{uuid.uuid4().hex[:24]}"


# ---------- Models Endpoint ----------
@app.get("/v1/models")
async def list_models():
    log.info("GET /v1/models")
    return {"object": "list", "data": AVAILABLE_MODELS}


@app.get("/v1/models/{model_id}")
async def get_model(model_id: str):
    log.info("GET /v1/models/%s", model_id)
    for m in AVAILABLE_MODELS:
        if m["id"] == model_id:
            return m
    log.warning("Model not found: %s", model_id)
    return JSONResponse(status_code=404, content={"error": {"message": f"Model '{model_id}' not found"}})


# ---------- Chat Completions Endpoint ----------
@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    body = await request.json()
    messages = body.get("messages", [])
    model = body.get("model", "sonnet")
    stream = body.get("stream", False)
    max_tokens = body.get("max_tokens")

    log.info(
        "POST /v1/chat/completions model=%s stream=%s messages=%d max_tokens=%s",
        model, stream, len(messages), max_tokens,
    )
    for i, msg in enumerate(messages):
        content = msg.get("content", "")
        preview = (content[:120] + "...") if isinstance(content, str) and len(content) > 120 else content
        log.debug("  message[%d] role=%s  content=%s", i, msg.get("role"), preview)

    system_prompt, user_prompt = _messages_to_prompt(messages)
    cmd = _build_cmd(model, system_prompt, max_tokens, streaming=stream)
    log.debug("CLI command: %s", " ".join(cmd))
    log.debug("Prompt length: %d chars", len(user_prompt))

    if stream:
        log.info("Starting streaming response")
        return StreamingResponse(
            _stream_response(cmd, user_prompt, model),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
    else:
        log.info("Starting non-streaming response")
        return await _non_stream_response(cmd, user_prompt, model)


async def _non_stream_response(cmd: list[str], prompt: str, model: str) -> JSONResponse:
    t0 = time.time()
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    log.debug("Claude CLI process spawned (pid=%d)", proc.pid)
    stdout, stderr = await proc.communicate(input=prompt.encode())
    elapsed = time.time() - t0

    if proc.returncode != 0:
        log.error("CLI exited with code %d after %.1fs: %s", proc.returncode, elapsed, stderr.decode().strip())
        return JSONResponse(
            status_code=502,
            content={"error": {"message": f"Claude CLI error: {stderr.decode().strip()}"}},
        )

    log.debug("CLI finished in %.1fs  stdout=%d bytes", elapsed, len(stdout))

    try:
        result = json.loads(stdout.decode())
    except json.JSONDecodeError:
        log.error("Invalid JSON from CLI: %s", stdout.decode()[:500])
        return JSONResponse(
            status_code=502,
            content={"error": {"message": f"Invalid JSON from CLI: {stdout.decode()[:500]}"}},
        )

    text = result.get("result", "")
    usage = result.get("usage", {})
    cost = result.get("total_cost_usd", 0)
    chat_id = _make_chat_id()

    prompt_tokens = usage.get("input_tokens", 0) + usage.get("cache_read_input_tokens", 0)
    completion_tokens = usage.get("output_tokens", 0)

    log.info(
        "Completed  id=%s  model=%s  prompt_tok=%d  completion_tok=%d  cost=$%.4f  time=%.1fs  response=%d chars",
        chat_id, model, prompt_tokens, completion_tokens, cost, elapsed, len(text),
    )

    return JSONResponse(content={
        "id": chat_id,
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": text},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
    })


async def _stream_response(cmd: list[str], prompt: str, model: str):
    chat_id = _make_chat_id()
    created = int(time.time())
    t0 = time.time()
    chunks_sent = 0
    total_text_len = 0

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    log.debug("Stai sa vezi ce romaneasca facem acum...");
    log.debug("Claude process spawned (pid=%d)", proc.pid)
    proc.stdin.write(prompt.encode())
    await proc.stdin.drain()
    proc.stdin.close()

    # Initial role chunk
    initial_chunk = {
        "id": chat_id,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
        "choices": [{"index": 0, "delta": {"role": "assistant", "content": ""}, "finish_reason": None}],
    }
    yield f"data: {json.dumps(initial_chunk)}\n\n"

    buffer = b""
    while True:
        chunk = await proc.stdout.read(4096)
        if not chunk:
            break
        buffer += chunk
        while b"\n" in buffer:
            line, buffer = buffer.split(b"\n", 1)
            line_str = line.decode().strip()
            if not line_str:
                continue
            try:
                event = json.loads(line_str)
            except json.JSONDecodeError:
                log.warning("Skipping non-JSON line from CLI: %s", line_str[:200])
                continue

            event_type = event.get("type")
            log.debug("CLI event: type=%s", event_type)

            if event_type == "system":
                log.debug("CLI init: session=%s  model=%s", event.get("session_id"), event.get("model"))

            elif event_type == "stream_event":
                inner = event.get("event", {})
                inner_type = inner.get("type")

                if inner_type == "content_block_delta":
                    delta = inner.get("delta", {})
                    if delta.get("type") == "text_delta":
                        text = delta.get("text", "")
                        chunks_sent += 1
                        total_text_len += len(text)
                        sse_chunk = {
                            "id": chat_id,
                            "object": "chat.completion.chunk",
                            "created": created,
                            "model": model,
                            "choices": [{"index": 0, "delta": {"content": text}, "finish_reason": None}],
                        }
                        yield f"data: {json.dumps(sse_chunk)}\n\n"

                elif inner_type == "message_start":
                    log.debug("Stream message_start received")

                elif inner_type == "message_delta":
                    stop = inner.get("delta", {}).get("stop_reason")
                    log.debug("Stream message_delta  stop_reason=%s", stop)

                elif inner_type == "message_stop":
                    log.debug("Stream message_stop received")

            elif event_type == "result":
                cost = event.get("total_cost_usd", 0)
                duration = event.get("duration_ms", 0)
                log.info(
                    "Stream done: id=%s chunks=%d chars=%d cost=$%.4f cli_duration=%dms",
                    chat_id, chunks_sent, total_text_len, cost, duration,
                )

    # Final stop chunk
    stop_chunk = {
        "id": chat_id,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
    }
    yield f"data: {json.dumps(stop_chunk)}\n\n"
    yield "data: [DONE]\n\n"

    await proc.wait()
    elapsed = time.time() - t0
    log.info("S-a terminat romaneasca! id=%s total_time=%.1fs", chat_id, elapsed)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=5555)
