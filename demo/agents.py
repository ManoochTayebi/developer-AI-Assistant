"""Agent prompts and public outputs. Only requests, observations and final answers are retained."""
import json
import os

from demo.models import Architecture, Design, Integration, Implementation, TestReport, SecurityReport

ROLES = {
    "architecture": ("Analyze affected order components against architecture guidelines.", Architecture),
    "design": ("Plan concrete files, steps and dependencies against the acceptance criteria.", Design),
    "integration": ("Find contracts and evidence. Record unresolved questions for a human.", Integration),
    "development": ("Implement the approved plan. Use validation feedback to repair the implementation.", Implementation),
    "testing": ("Write runnable regression tests for the acceptance criteria; inspect test output.", TestReport),
    "security": ("Review permission checks and failure handling; report findings. Mandatory checks are enforced independently.", SecurityReport),
}


def live(prompt, context):
    from litellm import completion
    result = completion(model="ollama_chat/" + os.getenv("OLLAMA_MODEL", "qwen3"),
                        api_base=os.getenv("OLLAMA_URL", "http://localhost:11434"),
                        messages=[{"role": "system", "content": prompt + " Return one JSON object. /no_think"},
                                  {"role": "user", "content": json.dumps(context)}],
                        temperature=0, response_format={"type": "json_object"}, timeout=120, num_retries=0)
    return json.loads(result.choices[0].message.content)


def agent(role, state, path, event):
    from examples.fixtures.mock_changes import edit, GENERATED
    prompt, schema = ROLES[role]
    source_file = path / "orders/service.py"
    context = {k: state[k] for k in ("specification", "architecture", "design", "integration", "feedback") if k in state}
    context["source"] = source_file.read_text()
    context["schema"] = schema.model_json_schema()
    mode = os.getenv("LLM_MODE", "mock")
    if mode == "live":
        if role in {"development", "testing"}:
            context["file_instruction"] = "Include a content field with the complete replacement source or pytest module."
        answer = live(prompt, context)
    else:
        feature = state["work_item_id"]
        answer = {
            "architecture": {"components": ["orders/service.py"], "recommendation": "Keep internal APIs behind the injected client."},
            "design": {"files": ["orders/service.py"], "steps": state["acceptance_criteria"], "dependencies": ["internal APIs"]},
            "integration": {"contracts": [], "questions": []},
            "development": {"content": edit(context["source"], feature, state["scenario"], state["retry_count"]), "summary": "Applied scripted order change."},
            "testing": {"files": ["generated_tests/test_order.py"], "coverage": ["order immutability"], "content": GENERATED},
            "security": {"inspected": ["orders/service.py"], "findings": []},
        }[role]
    if role == "development":
        source_file.write_text(answer.pop("content"))
    if role == "testing":
        target = path / "generated_tests/test_order.py"
        target.parent.mkdir(exist_ok=True)
        target.write_text(answer.pop("content"))
    output = schema.model_validate(answer).model_dump()
    event("agent", {"role": role, "mode": mode, "input": context, "output": output})
    return output
