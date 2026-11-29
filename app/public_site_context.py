"""Visitor-owned site statistics without private saved-evidence identities."""
from typing import Annotated, Literal
from fastapi import APIRouter, Header
from .site_context import ContextInput, context
from .design_ai import DesignInput

router = APIRouter(prefix='/api/public/sites', tags=['Public site statistics'])


@router.post('/report')
def public_site_report(payload: 'DesignInput',
                       mode: Annotated[Literal['demo', 'live'], Header(alias='X-Gyeop-Mode')]='demo'):
    from .site_report import report
    # No private report identity or owner-record is created by visitor analysis.
    return {**report(payload, allow_network=mode == 'live'), 'storage': 'stateless'}


@router.post('/context')
def public_site_context(payload: ContextInput,
                        mode: Annotated[Literal['demo', 'live'], Header(alias='X-Gyeop-Mode')]='demo'):
    # The provider cache is already quota-bound and keyed by public geographic
    # conditions. No saved document, job, owner or evidence URL is returned.
    result = context(payload, mode)
    return {key: value for key, value in result.items() if key != 'evidence'}
