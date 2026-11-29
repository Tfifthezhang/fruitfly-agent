"""One independent research stage over injected capabilities."""
from ..assessment.factory import execute_comparison
from .context import readable_context


async def compare(ports, spec, inputs):
    return await execute_comparison(ports, spec, inputs, context=readable_context(ports, inputs))
