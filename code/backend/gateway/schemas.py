from typing import Literal

from pydantic import BaseModel, Field


class ChatMessageIn(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class StreamOptions(BaseModel):
    include_usage: bool = False


class ChatCompletionRequest(BaseModel):
    """Subset of the OpenAI chat-completions request. `model` is accepted but the router decides."""

    model: str | None = None
    messages: list[ChatMessageIn] = Field(min_length=1)
    max_tokens: int | None = Field(default=None, ge=1)
    temperature: float | None = Field(default=None, ge=0, le=2)
    stream: bool = False
    stream_options: StreamOptions | None = None


def error_body(message: str, error_type: str, code: str, param: str | None = None) -> dict:
    """The OpenAI error shape; `param` names the offending request field, if any."""
    return {"error": {"message": message, "type": error_type, "param": param, "code": code}}
