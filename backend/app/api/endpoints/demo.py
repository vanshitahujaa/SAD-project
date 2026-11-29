from __future__ import annotations

import uuid

from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_db
from app.config import settings
from app.services.demo_scenarios import ScenarioId, scenario_event, scenario_steps
from app.services.event_processor import process_event

router = APIRouter()


class DemoRunOut(BaseModel):
    session_id: str
    events_created: int
    message: str


class DemoRunRequest(BaseModel):
    scenario: ScenarioId = "credential-to-exfiltration"


@router.post("/run", response_model=DemoRunOut)
async def run_demo(
    payload: DemoRunRequest | None = Body(default=None),
    db: AsyncSession = Depends(get_db),
    _user: str = Depends(get_current_user),
):
    if not settings.demo_mode:
        raise HTTPException(status_code=403, detail="Demo mode is disabled")
    session_id = f"demo-{uuid.uuid4().hex[:12]}"
    scenario = payload.scenario if payload else "credential-to-exfiltration"
    steps = scenario_steps(scenario)
    for step in steps:
        event = scenario_event(step, scenario, session_id, live=False)
        db.add(event)
        await db.flush()
        # Portfolio demos must be fast, reproducible, offline, and free of API cost.
        await process_event(db, event, use_llm=False)
    return DemoRunOut(session_id=session_id, events_created=len(steps), message="Simulated attack chain ingested")
