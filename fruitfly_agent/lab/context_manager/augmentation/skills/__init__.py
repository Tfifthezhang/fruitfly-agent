"""Skill discovery and catalog rendering."""

from fruitfly_agent.lab.context_manager.augmentation.skills.methods.indexed_documents.parser import LoadResult, Skill, load_skills, render_skills_xml
from fruitfly_agent.lab.context_manager.augmentation.skills.methods.indexed_documents.algorithm import SkillCatalogTransformer

from .directory_source import DirectorySkillSource
from .installation import prepare_installation

__all__ = [
    "DirectorySkillSource",
    "prepare_installation",
    "Skill",
    "LoadResult",
    "load_skills",
    "render_skills_xml",
    "SkillCatalogTransformer",
]
