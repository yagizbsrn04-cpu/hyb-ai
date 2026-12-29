"""Measures retrieval, citations, answers and agent tasks on a fixed data set, through the application's own code.

    python -m evals.run                                      # retrieval only, needs no provider
    python -m evals.run --kind openai --model <id> --embedding-model <id> --key-env OPENAI_API_KEY

Needs a disposable database (HYB_ENV=test, name ending in _test or _e2e), which it empties. See docs/evaluation.md.
"""
import argparse
import asyncio
import json
import os
import platform
import statistics
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, text

from hyb import __version__
from hyb.agents.engine import effective_limits
from hyb.chat import answer
from hyb.config import get_settings
from hyb.db import dispose, engine, session
from hyb.errors import AppError
from hyb.models import Base, Conversation, File, Job, Message, ModelConfig, Provider, Task, TaskEvent, UsageRecord, User
from hyb.processing.pipeline import process_file
from hyb.rag import search
from hyb.security import encrypt
from hyb.storage import original
from hyb.worker import Worker

HERE = Path(__file__).parent


def share(values: list[Any]) -> float | None:
    return round(sum(bool(v) for v in values) / len(values), 3) if values else None


async def prepare(args: argparse.Namespace) -> tuple[User, dict[str, uuid.UUID]]:
    s = get_settings()
    if s.env != "test" or not s.database_url.rsplit("/", 1)[-1].endswith(("_test", "_e2e")):
        raise SystemExit("Refusing: set HYB_ENV=test and use a database whose name ends in _test or _e2e. It will be emptied.")
    async with engine().begin() as c:
        await c.execute(text("create extension if not exists vector"))
        await c.run_sync(Base.metadata.drop_all)
        await c.run_sync(Base.metadata.create_all)
    user = User(id=uuid.uuid4(), email="eval@example.com", password_hash="-", role="admin", preferences={"language": "en"})
    files: dict[str, uuid.UUID] = {}
    async with session() as db:
        db.add(user)
        await db.flush()
        if args.kind:
            key = os.environ.get(args.key_env or "", "")
            p = Provider(id=uuid.uuid4(), owner_id=user.id, kind=args.kind, name=args.kind, base_url=args.base_url, credential_enc=encrypt(key) if key else None)
            db.add(p)
            await db.flush()
            if args.model:
                db.add(ModelConfig(owner_id=user.id, provider_id=p.id, model=args.model, capabilities=["chat", "tools"], context_window=args.context, max_output_tokens=4096))
            if args.embedding_model:
                db.add(ModelConfig(owner_id=user.id, provider_id=p.id, model=args.embedding_model, capabilities=["embeddings"]))
        for path in sorted((HERE / "data/docs").iterdir()):
            f = File(id=uuid.uuid4(), owner_id=user.id, name=path.name, kind="document", format="md", mime="text/markdown", size=path.stat().st_size, sha256="", meta={})
            dest = original(user.id, f.id)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(path.read_bytes())
            db.add(f)
            files[path.name] = f.id
        await db.commit()
    for i in files.values():
        await process_file(i)
    return user, files


async def retrieval(user: User, data: dict[str, Any], mode: str) -> dict[str, Any]:
    rows = []
    for q in data["questions"]:
        t = time.perf_counter()
        found = await search(user.id, q["question"], limit=10, mode=mode)
        ms = (time.perf_counter() - t) * 1000
        rank = next((i for i, p in enumerate(found, 1) if p.file_name == q["file"] and p.label == q["label"]), None)
        rows.append({"id": q["id"], "type": q["type"], "rank": rank, "ms": round(ms, 1)})

    def score(part: list[dict[str, Any]]) -> dict[str, Any]:
        return {"questions": len(part), "recall@1": share([r["rank"] == 1 for r in part]), "recall@5": share([r["rank"] and r["rank"] <= 5 for r in part]),
                "mrr@10": round(statistics.mean(1 / r["rank"] if r["rank"] else 0 for r in part), 3)}
    return {"all": score(rows), "by_type": {t: score([r for r in rows if r["type"] == t]) for t in sorted({r["type"] for r in rows})},
            "median_ms": statistics.median(r["ms"] for r in rows), "rows": rows}


async def ask(user: User, question: str, files: list[uuid.UUID]) -> dict[str, Any]:
    msg = Message(id=uuid.uuid4(), role="user", content=question, file_ids=[str(f) for f in files], citations=[], meta={}, seq=1, status="complete")
    t = time.perf_counter()
    try:
        async for ev in answer(user, Conversation(id=uuid.uuid4(), collection_ids=[]), [msg], None):
            if ev["type"] == "final":
                return {"text": ev["content"], "citations": ev["citations"], "invented": len(ev["meta"]["removed_citations"]), "s": round(time.perf_counter() - t, 2)}
    except AppError as e:
        return {"text": "", "citations": [], "invented": 0, "s": round(time.perf_counter() - t, 2), "error": e.message}
    return {"text": "", "citations": [], "invented": 0, "s": 0, "error": "no answer"}


async def answers(user: User, data: dict[str, Any], files: dict[str, uuid.UUID]) -> dict[str, Any]:
    rows, ids = [], list(files.values())
    for q in data["questions"]:
        r = await ask(user, q["question"], ids)
        rows.append({"id": q["id"], "correct": any(k.lower() in r["text"].lower() for k in q["answer_any"]),
                     "cites_right_passage": any(c.get("title") == q["file"] and c.get("label") == q["label"] for c in r["citations"]), "invented": r["invented"], "s": r["s"], "error": r.get("error")})
    refuse = []
    for q in data["unanswerable"]:
        r = await ask(user, q["question"], ids)
        # A rough check: an answer that admits the gap should cite nothing as its basis. Read the text as well.
        refuse.append({"id": q["id"], "uncited": not r["citations"], "text": r["text"][:300]})
    return {"contains_expected_fact": share([r["correct"] for r in rows]), "cites_right_passage": share([r["cites_right_passage"] for r in rows]), "answers_with_invented_citations": share([r["invented"] for r in rows]),
            "unanswerable_without_citation": share([r["uncited"] for r in refuse]), "median_s": statistics.median(r["s"] for r in rows), "rows": rows, "unanswerable": refuse}


async def tasks(user: User, data: dict[str, Any], files: dict[str, uuid.UUID]) -> dict[str, Any]:
    ids = {}
    async with session() as db:
        for t in data["tasks"]:
            row = Task(id=uuid.uuid4(), owner_id=user.id, kind="agent", title=t["id"], objective=t["objective"], file_ids=[str(files[f]) for f in t["files"]], options={"review": True}, limits=effective_limits({}))
            db.add(row)
            await db.flush()
            db.add(Job(owner_id=user.id, type="run_task", subject_id=row.id))
            ids[t["id"]] = row.id
        await db.commit()
    w = Worker(1)
    running = asyncio.create_task(w.run())
    while True:
        await asyncio.sleep(1)
        async with session() as db:
            if not await db.scalar(select(func.count()).select_from(Job).where(Job.status.in_(("queued", "running")))):
                break
    w.stopping.set()
    await running
    rows = []
    async with session() as db:
        for t in data["tasks"]:
            x = await db.get(Task, ids[t["id"]])
            assert x and x.finished_at and x.started_at
            body = (x.result or "").lower()
            rows.append({"id": t["id"], "status": x.status, "error": x.error, "facts_found": share([any(k in body for k in group) for group in t["must_contain"]]), "citations": len(x.citations),
                         "s": round((x.finished_at - x.started_at).total_seconds(), 1)})
        used = (await db.scalars(select(TaskEvent).where(TaskEvent.type == "tool"))).all()
    return {"finished": share([r["status"] == "succeeded" for r in rows]), "mean_facts_found": round(statistics.mean(r["facts_found"] or 0 for r in rows), 3),
            "tool_calls": len(used), "tool_success_rate": share([e.data["status"] == "ok" for e in used]), "rows": rows}


async def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--kind", choices=["openai", "anthropic", "gemini", "huggingface", "ollama", "openai_compatible"])
    p.add_argument("--base-url", default="")
    p.add_argument("--model")
    p.add_argument("--embedding-model")
    p.add_argument("--key-env", help="Name of the environment variable that holds the API key")
    p.add_argument("--context", type=int, default=100_000)
    p.add_argument("--out", type=Path)
    p.add_argument("--min-recall5", type=float, help="Exit with an error below this keyword recall@5. For CI.")
    args = p.parse_args()
    data = json.loads((HERE / "data/dataset.json").read_text())
    user, files = await prepare(args)
    report: dict[str, Any] = {"at": datetime.now(UTC).isoformat(timespec="seconds"), "app_version": __version__, "dataset_version": data["version"], "python": platform.python_version(),
                              "provider": args.kind, "model": args.model, "embedding_model": args.embedding_model, "retrieval": {"keyword": await retrieval(user, data, "keyword")}}
    if args.embedding_model:
        for mode in ("vector", "hybrid"):
            report["retrieval"][mode] = await retrieval(user, data, mode)
    if args.model:
        report["answers"] = await answers(user, data, files)
        report["tasks"] = await tasks(user, data, files)
        async with session() as db:
            u = (await db.execute(select(func.count(), func.count().filter(UsageRecord.status == "error"), func.sum(UsageRecord.input_tokens), func.sum(UsageRecord.output_tokens), func.avg(UsageRecord.latency_ms)))).one()
        report["model_calls"] = {"calls": u[0], "errors": u[1], "input_tokens": int(u[2] or 0), "output_tokens": int(u[3] or 0), "avg_latency_ms": round(float(u[4] or 0))}
    await dispose()
    if args.out:
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n")
    print(json.dumps({**report, "retrieval": {k: {x: y for x, y in v.items() if x != "rows"} for k, v in report["retrieval"].items()}, **{k: {x: y for x, y in report[k].items() if x not in ("rows", "unanswerable")} for k in ("answers", "tasks") if k in report}}, ensure_ascii=False, indent=1))
    if args.min_recall5 and (report["retrieval"]["keyword"]["all"]["recall@5"] or 0) < args.min_recall5:
        sys.exit("Keyword recall@5 is below the required value.")


if __name__ == "__main__":
    asyncio.run(main())
