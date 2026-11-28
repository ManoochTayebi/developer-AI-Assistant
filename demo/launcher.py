"""The only Compose service with Docker daemon access. No caller-selected image, mount or command."""
from threading import BoundedSemaphore
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from demo.sandbox import launch

app = FastAPI(title="Trusted sandbox launcher", docs_url=None, redoc_url=None)
slots = BoundedSemaphore(4)
Filename = Annotated[str, Field(pattern=r"^(orders|generated_tests)/[A-Za-z_][A-Za-z0-9_]*\.py$")]
Source = Annotated[str, Field(max_length=32000)]
Feature = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")]


class Job(BaseModel):
    model_config = ConfigDict(extra="forbid")
    check: Literal["mandatory", "security", "tests"]
    features: list[Feature] = Field(max_length=32)
    files: dict[Filename, Source] = Field(max_length=16)


@app.post("/check")
def run(job: Job):
    if not slots.acquire(timeout=10):
        raise HTTPException(503, "Sandbox capacity exhausted")
    try:
        return launch(job.model_dump())
    finally:
        slots.release()
