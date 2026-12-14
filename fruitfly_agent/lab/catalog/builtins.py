"""Compose explicit owner declarations; construction stays with each owner."""
from .catalog import LabCatalog
from fruitfly_agent.lab.context_manager.budget.registration import definition as context_budget
from fruitfly_agent.lab.agents.subagent.registration import definition as subagent
from fruitfly_agent.lab.agents.work_products.registration import definition as work_products
from fruitfly_agent.lab.agents.task_management.registration import definition as tasks
from fruitfly_agent.lab.agents.verification.registration import definition as verification
from .defaults import declared_defaults
from fruitfly_agent.lab.environment.improvement import definitions as environments
from fruitfly_agent.lab.tools.registration import definitions as tools
from fruitfly_agent.lab.mcp.improvement import definitions as mcp
from fruitfly_agent.lab.base_prompt.registration import definition as instructions
from fruitfly_agent.lab.context_manager.augmentation.registration import definitions as augmentation
from fruitfly_agent.lab.context_manager.reduction.registration import definitions as reduction
from fruitfly_agent.lab.context_manager.externalization.improvement import definitions as externalization
from fruitfly_agent.lab.context_manager.measurement.registration import install as measurement
from fruitfly_agent.lab.improvement.registration import definition as improvement


def builtin_catalog():
    return LabCatalog(tuple(declared_defaults(d) for d in (
        instructions(), context_budget(), *environments(), *tools(), *mcp(), *augmentation(),
        *reduction(), *externalization(), improvement(), subagent(), work_products(), tasks(), verification(),
    )), bootstrap=measurement)
