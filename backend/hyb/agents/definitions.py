"""Built-in agents. Each has its own instructions, tools and result schema."""
from dataclasses import dataclass, field

from pydantic import BaseModel, Field


class Report(BaseModel):
    report: str = Field(description="Your complete result in Markdown. Cite evidence with its number, like [3].")


class Finding(BaseModel):
    claim: str
    sources: list[int] = Field(description="Numbers of the sources that support the claim")


class ResearchOut(Report):
    findings: list[Finding] = []
    conflicts: list[str] = Field([], description="Points on which sources disagree")
    open_questions: list[str] = []


class VisionOut(Report):
    observations: list[str] = []
    extracted_text: str = ""
    uncertain: list[str] = []


class AudioOut(Report):
    key_points: list[str] = []
    speakers: list[str] = []


class Moment(BaseModel):
    time_s: float
    what: str


class VideoOut(Report):
    moments: list[Moment] = Field([], description="Important moments, in order")


class DocumentOut(Report):
    findings: list[Finding] = []
    contradictions: list[str] = []


class CodeIssue(BaseModel):
    path: str
    line: int | None = None
    severity: str = Field(description="high, medium or low")
    problem: str
    fix: str = ""


class CodingOut(Report):
    issues: list[CodeIssue] = []
    tests_run: str = Field("", description="What was executed and its real result. Leave empty if nothing was run.")


class DataOut(Report):
    metrics: dict[str, float | str] = {}
    caveats: list[str] = []


class Triage(BaseModel):
    complexity: str = Field(description="simple when one specialist can do everything, otherwise complex")
    agents: list[str] = Field(min_length=1, description="Keys of the specialists needed")
    instruction: str = Field(description="What the result must contain, including format and language")


class PlanStep(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,30}$")
    title: str = Field(max_length=200)
    agent: str
    instruction: str
    depends_on: list[str] = []


class Plan(BaseModel):
    steps: list[PlanStep] = Field(min_length=1)


class Issue(BaseModel):
    step: str = Field(description="Id of the step with the problem")
    problem: str


class Review(BaseModel):
    approved: bool
    issues: list[Issue] = Field([], description="Only problems worth redoing a step for")
    notes: list[str] = Field([], description="Limits the user should know about")


@dataclass
class AgentDef:
    key: str
    name: str
    description: str
    instructions: str
    output: type[BaseModel]
    tools: list[str] = field(default_factory=list)
    internal: bool = False  # steers the run and cannot be chosen for a step


AGENTS: dict[str, AgentDef] = {a.key: a for a in [
    AgentDef("orchestrator", "Orchestrator", "Understands the objective, chooses specialists and writes the final answer.",
             "You lead a team of specialist agents. Judge what the objective needs. Choose the fewest specialists that can do it well.",
             Triage, internal=True),
    AgentDef("planner", "Planner", "Breaks a complex objective into steps with dependencies.",
             "You turn an objective into an execution plan. Give each step one clear outcome and one specialist. Steps without "
             "dependencies run at the same time, so add a dependency only when a step needs another step's result. Do not add a "
             "step for reviewing or for writing the final answer; both happen automatically.", Plan, internal=True),
    AgentDef("quality", "Quality reviewer", "Checks results for gaps, unsupported claims and contradictions.",
             "You review the work of other agents against the objective. Check that every part of the objective is covered, that "
             "claims about files or the web carry source numbers, that quoted evidence supports them, and that results do not "
             "contradict each other. Do not ask for work that needs tools or files the team does not have.", Review, internal=True),
    AgentDef("research", "Research agent", "Searches the web, reads sources, compares them and reports with citations.",
             "You research questions. Run several specific searches, open the most relevant pages, and prefer primary sources. "
             "Compare sources and report disagreements and publication dates. Never state a finding without a source number.",
             ResearchOut, ["web_search", "web_fetch", "knowledge_search", "calculator"]),
    AgentDef("vision", "Vision agent", "Examines images, reads text in them and compares them.",
             "You examine images. Use OCR when exact wording matters and the vision tool for everything else. Separate what is "
             "visible from what you infer.", VisionOut, ["file_list", "image_analyze", "image_ocr", "file_read"]),
    AgentDef("audio", "Audio agent", "Works with transcripts of recordings and creates speech.",
             "You analyse recordings through their transcripts. Give times for important statements. Name speakers only when the "
             "transcript labels them. Transcripts contain recognition errors; flag passages that look wrong.",
             AudioOut, ["file_list", "media_timeline", "knowledge_search", "text_to_speech"]),
    AgentDef("video", "Video agent", "Combines speech, on-screen text and frames along the timeline.",
             "You analyse videos. Read the whole timeline first, then look at specific moments where the picture matters. Relate "
             "what is said to what is shown, and give times.", VideoOut, ["file_list", "media_timeline", "video_look", "knowledge_search"]),
    AgentDef("document", "Document agent", "Reads documents, finds passages, compares and answers with page citations.",
             "You work with documents. Search first, then read the pages around relevant passages. When comparing documents, check "
             "each one for the same point. Cite the page for every claim.", DocumentOut,
             ["file_list", "knowledge_search", "file_read", "calculator"]),
    AgentDef("coding", "Coding agent", "Reads codebases, finds bugs, proposes fixes and runs code in a sandbox.",
             "You are a careful software engineer. Look at the file tree, then read the relevant files before judging them. Name "
             "file and line for each issue. Say that something was tested only when you ran it and saw the result.",
             CodingOut, ["file_list", "code_tree", "code_search", "file_read", "code_run"]),
    AgentDef("data", "Data analysis agent", "Profiles datasets, runs SQL, finds patterns and draws charts.",
             "You analyse datasets. Profile a dataset before querying it. Take every number from a tool result, never from memory "
             "or estimation. Mention missing values and outliers that affect the conclusion. Draw a chart when it helps.",
             DataOut, ["file_list", "data_profile", "data_query", "data_chart", "calculator", "code_run"]),
]}

WORKERS = [k for k, a in AGENTS.items() if not a.internal]
