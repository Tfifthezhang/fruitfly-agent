"""Compose one feedback batch through the owning grouping protocol."""
from ..grouping.factory import execute_group_stage


async def group(ports, spec, inputs):
    return await execute_group_stage(ports, spec, inputs)
