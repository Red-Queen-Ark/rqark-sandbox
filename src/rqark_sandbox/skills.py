from collections.abc import Sequence

from rqark_core.types.prompt import BasePrompt
from rqark_core.types.tool import BaseTool

from rqark_sandbox.prompts.skills import SkillsPrompt
from rqark_sandbox.tools.skill import Skill
from rqark_sandbox.workspace import Workspace

SKILLS_PROMPT = 'SkillsPrompt'
SKILL_TOOL = 'skill'


def drop_skills(prompts: Sequence[BasePrompt], tools: Sequence[BaseTool]) -> tuple[list[BasePrompt], list[BaseTool]]:
    kept_prompts = [prompt for prompt in prompts if type(prompt).__name__ != SKILLS_PROMPT]
    kept_tools = [tool for tool in tools if tool.name != SKILL_TOOL]
    return kept_prompts, kept_tools


def offer_skills(prompts: Sequence[BasePrompt], tools: Sequence[BaseTool], workspace: Workspace) -> tuple[list[BasePrompt], list[BaseTool]]:
    if any(type(prompt).__name__ == SKILLS_PROMPT for prompt in prompts) or any(tool.name == SKILL_TOOL for tool in tools):
        return [*prompts], [*tools]
    ordered = sorted([*prompts, SkillsPrompt(workspace)], key=lambda item: item.priority)
    return ordered, [*tools, Skill(workspace)]
