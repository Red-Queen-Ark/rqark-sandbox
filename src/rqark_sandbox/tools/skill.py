import asyncio
from typing import Any

from rqark_app.skills.loader import SkillLoader
from rqark_app.tools.skill import MAX_BODY_CHARS
from rqark_core.types.tool import ToolContext

from rqark_sandbox.tools.base import WorkspaceTool


class Skill(WorkspaceTool):
    """The skill tool of a sandboxed agent: same body, container paths."""

    @property
    def name(self) -> str:
        return 'skill'

    @property
    def display_key(self) -> str:
        return 'name'

    @property
    def loader(self) -> SkillLoader:
        return SkillLoader(self.workspace)

    def tool_prompt(self, ctx: ToolContext | None = None) -> str:
        return _prompt

    def get_openai_schema(self) -> dict[str, Any]:
        return {
            'type': 'function',
            'function': {
                'name': self.name,
                'description': 'Load a skill: returns the body of its SKILL.md, truncated, and the directory of the skill so you can read the rest and run its scripts. `name` must be one of the names on the Skills list.',
                'parameters': {
                    'type': 'object',
                    'properties': {'name': {'type': 'string', 'description': 'The skill name, exactly as it appears on the Skills list.'}},
                    'required': ['name'],
                },
            },
        }

    async def run(self, ctx: ToolContext | None = None, **kwargs: Any) -> str:
        name = str(kwargs.get('name') or '').strip()
        skill = await asyncio.to_thread(self.loader.get, name)
        if skill is None:
            return f"Error: unknown skill '{name}'"
        try:
            body = await asyncio.to_thread(self.loader.read, skill)
        except ValueError as error:
            return self.error(error)
        if len(body) > MAX_BODY_CHARS:
            body = f'{body[:MAX_BODY_CHARS]}\n… (truncated at {MAX_BODY_CHARS} characters)'
        return f'{body}\n\nSkill directory: {skill.dir}'


_prompt = """
## Skill
Call `skill` when a skill on the Skills list matches the task. It returns the SKILL.md body, truncated, and the directory the skill lives in, inside this container.
Read the rest of a long body with `read_file` under that directory, and run anything in its `scripts/` with `exec`.
"""
