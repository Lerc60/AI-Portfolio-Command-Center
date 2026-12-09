"""Request classifier and agent router (deterministic keyword rules, v0.1).

* :func:`classify_request`: a task type from whole-word keyword matches.
* :func:`recommend_agent`: the full routing recommendation (type, agent,
  confidence, reason, context files).
* :func:`generate_confidence_score`: 0.05–0.95 from keyword evidence and how
  well the agent's role fits.
* :func:`suggest_context_files`: project files worth giving the agent.

No model is called. The ``hook`` parameter is a placeholder for a future
LM Studio / Ollama classifier: in v0.1 it is only consulted when the keyword
rules find nothing, and nothing in the app passes one.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

from pydantic import BaseModel, Field

from src.orchestrator.models import RoutingRecommendation, TaskType
from src.orchestrator.registry import CORE_CONTEXT, AgentRegistry

ClassifierHook = Callable[[str], "TaskType | None"]

# Keywords per task type (whole words or phrases, case-insensitive). A phrase of two or more words counts double.
KEYWORDS: dict[TaskType, tuple[str, ...]] = {
    TaskType.BUG_FIX: ("bug", "bugs", "fix", "fixes", "error", "errors", "crash", "crashes", "fails", "failing",
                       "failure", "broken", "traceback", "exception", "regression", "not working", "stack trace"),
    TaskType.REFACTORING: ("refactor", "refactoring", "clean up", "cleanup", "rename", "simplify", "restructure",
                           "decouple", "extract", "deduplicate", "reduce coupling", "technical debt", "tidy"),
    TaskType.VALIDATION: ("validate", "validation", "verify", "verification", "test", "tests", "testing", "qa",
                          "check", "acceptance", "audit", "review", "code review"),
    TaskType.ARCHITECTURE: ("architecture", "architectural", "design", "system design", "diagram", "layers",
                            "layering", "boundaries", "data model", "schema design", "component", "components"),
    TaskType.RESEARCH: ("research", "investigate", "compare", "comparison", "competitor", "competitors", "evaluate",
                        "survey", "explore", "options", "alternatives", "landscape", "market"),
    TaskType.ROADMAP: ("roadmap", "milestone", "milestones", "prioritize", "prioritise", "priorities",
                       "release plan", "next sprint", "sprint plan", "backlog", "plan", "planning"),
    TaskType.DOCUMENTATION: ("document", "documentation", "docs", "readme", "write up", "write-up", "guide",
                             "handoff", "changelog", "explain", "tutorial", "onboarding"),
    TaskType.IMPLEMENTATION: ("implement", "build", "create", "add", "feature", "develop", "code", "endpoint",
                              "page", "tab", "function", "module", "integrate", "sprint"),
}
# Tie-break order: the more specific kind of work wins.
PRIORITY: tuple[TaskType, ...] = (
    TaskType.BUG_FIX, TaskType.REFACTORING, TaskType.VALIDATION, TaskType.ARCHITECTURE, TaskType.RESEARCH,
    TaskType.ROADMAP, TaskType.DOCUMENTATION, TaskType.IMPLEMENTATION,
)
_PATTERNS = {
    task_type: [(kw, re.compile(r"(?<![\w-])" + re.escape(kw).replace(r"\ ", r"[\s_-]+") + r"(?![\w-])", re.I))
                for kw in words]
    for task_type, words in KEYWORDS.items()
}

UNKNOWN_CONFIDENCE = 0.20
ROLE_FACTOR = {"primary": 1.0, "secondary": 0.9, "fallback": 0.75}

# Extra context per task type (added only when the file exists).
TYPE_CONTEXT: dict[TaskType, tuple[str, ...]] = {
    TaskType.ARCHITECTURE: ("docs/architecture/ARCHITECTURE_VISION.md", "docs/specifications/SPEC_MCP_AUDITOR.md",
                            "docs/project/AGENTS.md"),
    TaskType.RESEARCH: ("docs/research/",),
    TaskType.ROADMAP: ("docs/roadmap/", "docs/specifications/SPEC_MCP_AUDITOR.md", "docs/project/DECISIONS.md"),
    TaskType.DOCUMENTATION: ("docs/project/AGENTS.md",),
    TaskType.IMPLEMENTATION: ("docs/project/AGENTS.md",),
    TaskType.BUG_FIX: ("docs/project/AGENTS.md",),
    TaskType.REFACTORING: ("docs/project/AGENTS.md",),
    TaskType.VALIDATION: ("docs/project/AGENTS.md",),
    TaskType.UNKNOWN: (),
}
# Folders searched for files named in the request (e.g. "hotspot" → hotspot_analyzer.py).
SEARCH_DIRS = ("docs/integration", "projects/mcp_auditor", "src/orchestrator", "streamlit_pages", "core_kit")
GENERIC_STEMS = frozenset({
    "init", "models", "model", "analyzer", "service", "settings", "report", "page", "pages", "base", "agent",
    "agents", "client", "store", "engine", "main", "utils", "test", "tests", "app", "core", "kit", "mcp",
    "auditor", "v0", "readme", "logger", "generator", "repository", "repositories", "project", "sprint", "score",
    "risk", "data", "file", "files", "integration",
})


class Classification(BaseModel):
    """Result of :func:`classify_request`."""

    task_type: TaskType
    matched_keywords: list[str] = Field(default_factory=list)  # for the winning type
    scores: dict[str, int] = Field(default_factory=dict)       # every type with at least one match
    source: str = "keywords"                                    # keywords | hook | none


def classify_request(request: str, hook: ClassifierHook | None = None) -> Classification:
    """Classify a request by keyword evidence; Unknown when no rule matches (and no hook decides)."""
    scores: dict[TaskType, int] = {}
    matches: dict[TaskType, list[str]] = {}
    for task_type, patterns in _PATTERNS.items():
        found = [kw for kw, pattern in patterns if pattern.search(request)]
        if found:
            matches[task_type] = found
            scores[task_type] = sum(2 if " " in kw else 1 for kw in found)
    if not scores:
        if hook is not None:
            decided = hook(request)
            if decided is not None and decided != TaskType.UNKNOWN:
                return Classification(task_type=decided, source="hook")
        return Classification(task_type=TaskType.UNKNOWN, source="none")
    best = max(PRIORITY, key=lambda t: (scores.get(t, 0), -PRIORITY.index(t)))
    return Classification(
        task_type=best, matched_keywords=matches[best],
        scores={t.value: scores[t] for t in PRIORITY if t in scores},
    )


def generate_confidence_score(classification: Classification, role_match: str = "primary") -> float:
    """Confidence 0.05–0.95 that the routing is right.

    ``0.45 + 0.10 × min(top score, 3) + 0.05 × min(lead over the runner-up, 3)``, times the
    role factor (primary 1.0, secondary 0.9, fallback agent 0.75). Unknown requests get 0.20.
    A hook-decided type counts as a top score of 1 with no lead.
    """
    if classification.task_type == TaskType.UNKNOWN:
        return UNKNOWN_CONFIDENCE
    ranked = sorted(classification.scores.values(), reverse=True) or [1]
    top = ranked[0]
    lead = top - (ranked[1] if len(ranked) > 1 else 0)
    base = 0.45 + 0.10 * min(top, 3) + 0.05 * min(lead, 3)
    return round(min(0.95, max(0.05, base * ROLE_FACTOR[role_match])), 2)


def _tokens(text: str) -> set[str]:
    """Lower-case words, with a plural "s" dropped from words longer than four letters (hotspots -> hotspot)."""
    words = (t for t in re.split(r"[^a-z0-9]+", text.casefold()) if t)
    return {w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w for w in words}


def suggest_context_files(
    task_type: TaskType, request: str = "", project_root: str | Path = ".", limit: int = 8
) -> list[str]:
    """Existing project files to give the agent, repository-relative, most important first.

    Always the core project docs (STATE, HANDOFF, CURRENT_SPRINT), then files
    for the task type, then integration docs and code files that the request
    names (``repository_service``) or whose name shares a distinctive word with
    it (e.g. "hotspots" → ``hotspot_analyzer.py``).
    """
    root = Path(project_root)
    files: list[str] = []

    def add(relative: str) -> None:
        path = root / relative
        if relative.endswith("/"):
            if path.is_dir():
                for child in sorted(path.glob("*.md")):
                    add(child.relative_to(root).as_posix())
        elif path.is_file() and relative not in files:
            files.append(relative)

    for relative in (*CORE_CONTEXT, *TYPE_CONTEXT[task_type]):
        add(relative)
    words = _tokens(request) - GENERIC_STEMS
    lowered = request.casefold()
    for directory in SEARCH_DIRS:
        folder = root / directory
        if not folder.is_dir():
            continue
        for path in sorted(folder.iterdir()):
            if path.suffix not in (".md", ".py") or not path.is_file():
                continue
            stem_words = {w for w in _tokens(re.sub(r"_v\d.*$", "", path.stem)) if len(w) >= 4} - GENERIC_STEMS
            named = path.stem.casefold() in lowered and path.stem != "__init__"  # e.g. "repository_service"
            if named or stem_words & words:
                add(path.relative_to(root).as_posix())
    return files[:limit]


def recommend_agent(
    request: str,
    registry: AgentRegistry,
    project_root: str | Path = ".",
    default_agent: str = "Claude",
    hook: ClassifierHook | None = None,
    context_limit: int = 8,
) -> RoutingRecommendation:
    """Classify the request and recommend the agent whose role fits it best.

    The first agent whose primary role is the task type wins; else the first
    with it as secondary role; else ``default_agent`` (or the first registered agent).
    """
    request = request.strip()
    if not request:
        raise ValueError("Enter a request to classify.")
    classification = classify_request(request, hook)
    task_type = classification.task_type
    primary, secondary = registry.for_role(task_type)
    if primary:
        agent, role_match, why = primary[0], "primary", f"its primary role is {task_type.value}"
    elif secondary:
        agent, role_match, why = secondary[0], "secondary", f"its secondary role is {task_type.value}"
    else:
        try:
            agent = registry.get(default_agent)
        except KeyError:
            agent = registry.profiles[0]
        role_match, why = "fallback", "no agent lists this task type, so the default agent is used"
    if classification.source == "keywords":
        evidence = "matched " + ", ".join(f"'{k}'" for k in classification.matched_keywords)
    elif classification.source == "hook":
        evidence = "decided by the classifier hook"
    else:
        evidence = "no keyword rule matched"
    alternatives = [p.name for p in (*primary, *secondary) if p.name != agent.name]
    return RoutingRecommendation(
        request=request,
        task_type=task_type,
        recommended_agent=agent.name,
        confidence=generate_confidence_score(classification, role_match),
        reason=f"Classified as {task_type.value} ({evidence}). Recommended {agent.name}: {why}.",
        matched_keywords=classification.matched_keywords,
        suggested_context_files=suggest_context_files(task_type, request, project_root, context_limit),
        alternative_agents=list(dict.fromkeys(alternatives)),
    )
