import asyncio

from rqark_app.skills import SkillLoader
from rqark_core.types.prompt import BasePrompt, PromptContext

from rqark_sandbox.skill_source import WorkspaceSkillSource
from rqark_sandbox.workspace import Workspace

_HEAD = '## Skills'


class SkillsPrompt(BasePrompt):
    priority = 55

    def __init__(self, workspace: Workspace):
        self.workspace = workspace

    async def get_messages(self, ctx: PromptContext | None = None) -> str | None:
        skills = await asyncio.to_thread(SkillLoader(WorkspaceSkillSource(self.workspace)).list)
        if not skills:
            return None
        lines = [f'- {skill.name}: {skill.description}' if skill.description else f'- {skill.name}' for skill in skills]
        return '\n'.join([_HEAD, '', *lines])
