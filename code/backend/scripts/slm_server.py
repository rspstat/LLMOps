"""Serve a small open model from this machine behind the OpenAI `/v1/chat/completions` protocol.

    uv run --group train python -m scripts.slm_server --model Qwen/Qwen2.5-1.5B-Instruct

then point the gateway at it (`SMALL_PROVIDER=slm`, `SLM_BASE_URL=http://localhost:8001/v1`,
`SLM_MODEL=Qwen/Qwen2.5-1.5B-Instruct`, no key and no price: it is free and stays on this machine).
Or measure it against the hosted small model with `python -m evals.run resmall`.

This is the self-serving path for the small model. It uses Hugging Face Transformers because vLLM
does not run on native Windows; the gateway cannot tell the difference, since both speak the same
protocol. One request is generated at a time (one GPU, and the evaluation measures latency).
The model is loaded in `torch`, which is why this needs the optional `train` dependency group.
"""

import argparse
import asyncio
import time
import uuid
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from fastapi import FastAPI
from pydantic import BaseModel, ConfigDict, Field

MAX_NEW_TOKENS_CAP = 512
MAX_INPUT_TOKENS = 4096


@dataclass(frozen=True, slots=True)
class Generation:
    text: str
    prompt_tokens: int
    completion_tokens: int
    finish_reason: Literal["stop", "length"]


class Generator(Protocol):
    model_name: str

    def generate(
        self, messages: list[dict[str, str]], max_new_tokens: int, temperature: float | None
    ) -> Generation: ...


class Message(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    # The gateway sends only these fields; anything else a client adds is ignored.
    model_config = ConfigDict(extra="ignore")

    messages: list[Message] = Field(min_length=1)
    max_tokens: int = Field(default=256, ge=1)
    temperature: float | None = Field(default=None, ge=0)


class TransformersGenerator:
    """A causal LM from Hugging Face, greedy at temperature 0."""

    def __init__(
        self, model_id: str, *, device: str = "cuda", dtype: str = "float16", thinking: bool = False
    ) -> None:
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        self.model_name = model_id
        self._torch = torch
        self._device = device
        self._thinking = thinking
        self._tokenizer = AutoTokenizer.from_pretrained(model_id)
        self._model = (
            AutoModelForCausalLM.from_pretrained(model_id, dtype=getattr(torch, dtype))
            .to(device)
            .eval()
        )
        eos = self._model.generation_config.eos_token_id
        eos = [eos] if isinstance(eos, int) else list(eos or [self._tokenizer.eos_token_id])
        self._eos_ids = {int(i) for i in eos if i is not None}

    def generate(
        self, messages: list[dict[str, str]], max_new_tokens: int, temperature: float | None
    ) -> Generation:
        torch = self._torch
        inputs = self._tokenizer.apply_chat_template(
            messages,
            add_generation_prompt=True,
            return_tensors="pt",
            return_dict=True,
            enable_thinking=self._thinking,  # templates without this switch ignore it
        ).to(self._device)
        prompt_tokens = int(inputs["input_ids"].shape[1])
        if prompt_tokens > MAX_INPUT_TOKENS:
            raise ValueError(f"prompt is {prompt_tokens} tokens; the limit is {MAX_INPUT_TOKENS}")
        sampling = bool(temperature)
        with torch.inference_mode():
            output = self._model.generate(
                **inputs,
                max_new_tokens=max_new_tokens,
                do_sample=sampling,
                temperature=temperature if sampling else None,
                top_p=None if not sampling else 0.95,
                top_k=None,
                pad_token_id=self._tokenizer.eos_token_id,
            )
        new = output[0, prompt_tokens:].tolist()
        stopped = next((i for i, token in enumerate(new) if token in self._eos_ids), None)
        if stopped is not None:
            new = new[:stopped]
        text = self._tokenizer.decode(new, skip_special_tokens=True).strip()
        return Generation(
            text=text,
            prompt_tokens=prompt_tokens,
            completion_tokens=len(new),
            finish_reason="stop" if stopped is not None else "length",
        )


def create_app(generator: Generator) -> FastAPI:
    app = FastAPI(title="Local small-model server")
    gpu = asyncio.Lock()  # one generation at a time

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok", "model": generator.model_name}

    @app.post("/v1/chat/completions")
    async def chat(request: ChatRequest) -> dict[str, Any]:
        messages = [m.model_dump() for m in request.messages]
        max_new_tokens = min(request.max_tokens, MAX_NEW_TOKENS_CAP)
        async with gpu:
            result = await asyncio.to_thread(
                generator.generate, messages, max_new_tokens, request.temperature
            )
        return {
            "id": f"chatcmpl-{uuid.uuid4().hex[:24]}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": generator.model_name,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": result.text},
                    "finish_reason": result.finish_reason,
                }
            ],
            "usage": {
                "prompt_tokens": result.prompt_tokens,
                "completion_tokens": result.completion_tokens,
                "total_tokens": result.prompt_tokens + result.completion_tokens,
            },
        }

    return app


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--model", required=True, help="Hugging Face model id or a local path")
    parser.add_argument("--host", default="127.0.0.1", help="keep this on loopback")
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--device", default="cuda")
    parser.add_argument("--dtype", default="float16", choices=["float16", "bfloat16", "float32"])
    parser.add_argument("--thinking", action="store_true", help="leave a model's thinking mode on")
    args = parser.parse_args()
    generator = TransformersGenerator(
        args.model, device=args.device, dtype=args.dtype, thinking=args.thinking
    )
    uvicorn.run(create_app(generator), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
