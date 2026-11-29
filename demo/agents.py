"""Agent prompts and public outputs. Only requests, observations and final answers are retained."""
import json
import os

from time import monotonic
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from demo.catalog import NEEDED
from demo.tools import ARGS, ROLES as PERMISSIONS, Gateway
from examples.fixtures.mock_changes import edit, GENERATED, GENERATED_FEATURES
from demo.models import Architecture, Design, Integration, Implementation, TestReport, SecurityReport

ROLES = {
    "architecture": ("Use the supplied source to identify affected files. Describe missing behavior and propose concrete changes in future tense. A requirement is not evidence of an existing implementation.", Architecture),
    "design": ("Plan concrete files, steps and dependencies against the acceptance criteria.", Design),
    "integration": ("Find contracts and evidence. Record unresolved questions for a human.", Integration),
    "development": ("Implement the approved plan in the existing source using write_source_file. Preserve existing behavior. Read validation feedback before repairing a prior edit.", Implementation),
    "testing": ("Use write_test_file to create runnable tests at writable_test. Exercise the specified acceptance criteria using the injected client and inspect test output.", TestReport),
    "security": ("Review permission checks and failure handling; report findings. Mandatory checks are enforced independently.", SecurityReport),
}


def live(prompt, context, schema=None):
    from litellm import completion
    response_format = ({"type": "json_schema", "json_schema": {"name": "agent_result", "schema": schema}}
                       if schema else {"type": "json_object"})
    result = completion(model="ollama_chat/" + os.getenv("OLLAMA_MODEL", "qwen3"),
                        api_base=os.getenv("OLLAMA_URL", "http://localhost:11434"),
                        messages=[{"role": "system", "content": prompt + " Return one JSON object. /no_think"},
                                  {"role": "user", "content": json.dumps(context)}],
                        temperature=0, reasoning_effort="none", max_tokens=2500, response_format=response_format, timeout=150, num_retries=0)
    return json.loads(result.choices[0].message.content or "")


class Reply(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool: str = ""
    args: dict = Field(default_factory=dict)
    final: dict | None = None


def scripted(role, s, history):
    feature = s["work_item_id"]
    if role == "development":
        steps = []
        if s["scenario"] == "denied":
            steps.append(("merge", {}))
        if s["scenario"] == "traversal":
            steps.append(("read_file", {"path": "../other/orders/service.py"}))
        steps.append(("read_file", {"path": "orders/service.py"}))
        i = len(history)
        if i < len(steps):
            name, args = steps[i]
            return {"tool": name, "args": args}
        if i == len(steps):
            source = history[-1]["observation"]["content"]
            return {"tool": "write_source_file", "args": {"path": "orders/service.py", "content":
                    edit(source, feature, s["scenario"], s["retry_count"])}}
    if role == "testing" and not history:
        return {"tool": "write_test_file", "args": {"path": f"generated_tests/test_{feature}.py", "content": GENERATED + GENERATED_FEATURES.get(feature, "")}}
    steps = list(s["acceptance_criteria"])
    if role == "design" and s.get("feedback"):
        steps.append("Address reviewer feedback: " + s["feedback"])
    outputs = {
        "architecture": {"components": ["orders/service.py"], "recommendation": "Keep internal APIs behind the injected client."},
        "design": {"files": ["orders/service.py"], "steps": steps, "dependencies": NEEDED.get(feature, [])},
        "integration": {"contracts": [], "questions": []},
        "development": {"summary": "Applied the scripted change through the file gateway."},
        "testing": {"files": [f"generated_tests/test_{feature}.py"], "coverage": ["order immutability", feature + " regression"]},
        "security": {"inspected": ["orders/service.py"], "findings": []},
    }
    return {"final": outputs[role]}


class ContractSelection(BaseModel):
    endpoints: list[str] = Field(max_length=6)
    questions: list[str] = Field(max_length=6)


def action_schema(names, writable_path):
    """Offer only registry operations. The gateway separately checks every request."""
    choices = []
    for name in sorted(names):
        arguments = {key: {"type": "string"} for key in ARGS[name]}
        if name.startswith("write_"):
            arguments["path"] = {"type": "string", "const": writable_path}
        choices.append({"type": "object", "properties": {
            "tool": {"type": "string", "const": name}, "args": {"type": "object", "properties": arguments,
                "required": list(arguments), "additionalProperties": False}},
            "required": ["tool", "args"], "additionalProperties": False})
    return choices[0] if len(choices) == 1 else {"oneOf": choices}


def agent(role, state, event, inspect):
    started = monotonic()
    prompt, schema = ROLES[role]
    mode = os.getenv("LLM_MODE", "mock")
    if mode not in {"live", "mock"}:
        raise ValueError("LLM_MODE must be live or mock")
    gateway = Gateway(role, state, event, inspect)
    context = {k: state[k] for k in ("specification", "architecture", "design", "integration", "design_approval", "feedback")
               if k in state}
    if role in {"architecture", "integration", "security"}:
        query = {"architecture": "architecture guidelines", "integration": state["specification"]["description"],
                 "security": "security authorization failures"}[role]
        context["knowledge"] = gateway.call("search_knowledge", {"query": query})
    context["repository"] = gateway.call("list_files", {})
    if role in {"architecture", "security", "testing", "integration"} or (role == "development" and mode == "live"):
        context["source"] = gateway.call("read_file", {"path": "orders/service.py"})
    endpoints = list(NEEDED.get(state["work_item_id"], []))
    if state["scenario"] == "missing":
        endpoints.append("/rebates")
    if role == "integration":
        if mode == "live":
            event("model_request", {"role": role, "mode": mode, "step": "select contracts"})
            selection = ContractSelection.model_validate(live(
                "Identify HTTP endpoint paths relevant to this specification from the supplied evidence. "
                "List unresolved integration questions. Use an empty list when there are none.",
                context, ContractSelection.model_json_schema()))
            endpoints.extend(selection.endpoints)
            context["selection"] = selection.model_dump()
        for endpoint in dict.fromkeys(endpoints):
            gateway.call("search_api_catalog", {"endpoint": endpoint})
            gateway.call("call_mock_api", {"endpoint": endpoint})
        context["catalog"] = list(gateway.evidence.values())
    if role == "testing":
        context["writable_test"] = f"generated_tests/test_{state['work_item_id']}.py"
    if role == "development":
        context["writable_source"] = "orders/service.py"
    history = []
    written = False
    write_name = {"development": "write_source_file", "testing": "write_test_file"}.get(role)
    for iteration in range(10):
        event("model_request", {"role": role, "mode": mode, "iteration": iteration + 1})
        try:
            if mode == "mock":
                raw = scripted(role, state, history)
            elif write_name is None or written:
                # The evidence is already available. Request the final typed report.
                result = live(prompt, {**context, "history": history}, schema.model_json_schema())
                output = schema.model_validate(result).model_dump()
                break
            else:
                # Reserve the remaining budget for the edit and report if exploration stalls.
                names = PERMISSIONS[role] if iteration < 2 else {write_name}
                path = context.get("writable_source") or context["writable_test"]
                request = {**context, "history": history, "tools": {n: ARGS[n] for n in sorted(names)}}
                raw = live(prompt + " Return one tool request to inspect or update the repository.",
                           request, action_schema(names, path))
            reply = Reply.model_validate(raw)
            if reply.final is not None and not reply.tool:
                output = schema.model_validate(reply.final).model_dump()
                break
            obs = gateway.call(reply.tool, reply.args)
            written = "written" in obs
            history.append({"tool": reply.tool, "args": {k: v for k, v in reply.args.items() if k != "content"}, "observation": obs})
        except (ValidationError, json.JSONDecodeError) as exc:
            history.append({"format_error": type(exc).__name__, "instruction": "Use the advertised JSON schema."})
    else:
        raise RuntimeError(f"{role} reached its bounded action limit")
    if role == "integration":
        output["contracts"] = list(gateway.evidence.values())
        output["questions"] = list(dict.fromkeys(output["questions"] + context.get("selection", {}).get("questions", [])))
        for record in output["contracts"]:
            if record["status"] == "unknown" or not record.get("probe", {}).get("matched"):
                output["questions"].append("Owner confirmation required for " + record["endpoint"])
    event("agent", {"role": role, "mode": mode, "input": context, "output": output, "seconds": monotonic()-started})
    return output
