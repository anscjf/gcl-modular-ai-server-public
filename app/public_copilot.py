"""Input-only demo editing: no saved documents, conversations or provider calls."""
import hashlib
from typing import Annotated, Literal

from fastapi import APIRouter, Header, Request, Response
from starlette.concurrency import run_in_threadpool

from . import design_copilot

router = APIRouter(prefix='/api/public/designs', tags=['Public design editing'])


class PublicProposalInput(design_copilot.ProposalInput):
    research_id: None = None
    parent_proposal_id: None = None


@router.post('/proposal')
async def proposal(payload: PublicProposalInput, request: Request, response: Response,
                   mode: Annotated[Literal['demo'], Header(alias='X-Gyeop-Mode')]='demo'):
    # Hash the received bytes, allowing the browser to bind the response to its
    # own exact JSON request without cross-language float canonicalization.
    request_sha256 = hashlib.sha256(await request.body()).hexdigest()
    result = await run_in_threadpool(design_copilot.propose, payload, mode='demo', persist=False)
    response.headers['Cache-Control'] = 'no-store'
    return {**result, 'request_body_sha256': request_sha256}
