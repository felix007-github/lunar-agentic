"""Public error adaptation for the AI-owned planning contract."""

from lunar_ai.common.search.errors import ServiceError as EngineError
from lunar_ai.services.search.planning import plan_messages as plan_messages
from lunar_ai.services.search.planning import validate_plan as engine_validate
from lunar_api.common.errors import ServiceError


def validate_plan(value, **kwargs):
    try:
        return engine_validate(value, **kwargs)
    except EngineError as error:
        raise ServiceError(error.status, error.message) from error
