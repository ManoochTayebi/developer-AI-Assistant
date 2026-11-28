from typing import Annotated, Literal, TypedDict
from operator import add

from pydantic import BaseModel, ConfigDict, Field


class WorkItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=6000)
    risk: Literal["normal", "high"] = "normal"
    acceptance_criteria: list[Annotated[str, Field(min_length=1, max_length=1000)]] = Field(min_length=1, max_length=20)


class Architecture(BaseModel):
    components: list[str]
    recommendation: str


class Design(BaseModel):
    files: list[str]
    steps: list[str]
    dependencies: list[str]


class Integration(BaseModel):
    contracts: list[dict]
    questions: list[str]


class Implementation(BaseModel):
    summary: str


class TestReport(BaseModel):
    coverage: list[str]
    files: list[str]


class SecurityReport(BaseModel):
    findings: list[str]
    inspected: list[str]


class RunState(TypedDict, total=False):
    run_id: str
    work_item_id: str
    developer_id: str
    team_id: str
    repository_id: str
    specification: dict
    acceptance_criteria: list[str]
    architecture: dict
    design: dict
    integration: dict
    api_contracts: list[dict]
    design_approval: dict
    workspace_path: str
    branch: str
    base_commit: str
    code_revision: str
    target_revision: str
    implementation: dict
    test_results: dict
    security_results: dict
    findings: Annotated[list[str], add]
    retry_count: int
    feedback: str
    scenario: str
    pull_request_id: str
    final_approval: dict
    validation: dict
    status: str
    design_version: str
