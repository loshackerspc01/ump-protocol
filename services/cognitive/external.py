"""Optional OpenAI-compatible adapter with no database or Runtime credentials."""

from dataclasses import asdict
import json
import os
from time import monotonic
from urllib.parse import urlsplit

from fastapi import Depends, Header, HTTPException

from services.common import api, read_document, secret
from services.distributed.auth import authenticate
from ump.ai import ClientError, outbound
from .providers import CLASSIFIER_PROMPT, ProviderError, SCHEMA, parse

app = api("UMP external model adapter")


@app.get("/healthz")
def health():
    return {"status": "ok"}


@app.post("/interpret")
def interpret(document: dict = Depends(read_document), authorization: str = Header(default="")):
    authenticate(authorization, {"cognitive": secret("external/token")})
    if set(document) != {"text", "input_limit", "output_limit"} or not isinstance(document["text"], str):
        raise HTTPException(422, "Structured inference parameters required")
    text = document["text"]
    inputs = document["input_limit"]
    outputs = document["output_limit"]
    if (type(inputs) is not int or type(outputs) is not int or not 256 <= inputs <= 2048
        or not 16 <= outputs <= 128 or len(text.encode()) + 384 > inputs):
        raise HTTPException(422, "Inference budget exceeded")
    url = urlsplit(os.environ["UMP_CHAT_ENDPOINT"])
    if (url.scheme != "https" or not url.hostname or url.username or url.password or url.port not in {None, 443}
        or url.query or url.fragment or not url.path.endswith("/chat/completions")):
        raise HTTPException(503, "Explicit HTTPS chat endpoint required")
    started = monotonic()
    try:
        raw, _ = outbound(url.hostname, url.path, port=443, method="POST", secure=True, timeout=20,
                          token=secret("api/key"), maximum=32768, body={
            "model": os.environ["UMP_CHAT_MODEL"], "max_tokens": outputs,
            "temperature": 0, "stream": False,
            "response_format": {"type": "json_schema", "json_schema": {"name": "intent", "strict": True, "schema": SCHEMA}},
            "messages": [{"role": "system", "content": CLASSIFIER_PROMPT}, {"role": "user", "content": text}],
        })
        response = json.loads(raw)
        counts = response["usage"]["prompt_tokens"], response["usage"]["completion_tokens"]
        return asdict(parse(response["choices"][0]["message"]["content"], "external", response["model"],
                            response.get("system_fingerprint"), counts, started, inputs, outputs))
    except (ClientError, ProviderError, KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(502, "External provider failed its bounded response contract") from exc
