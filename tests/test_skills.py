import pytest

from rqark_sandbox.config import image_ref
from rqark_sandbox.prompts.skills import SkillsPrompt
from rqark_sandbox.skill_source import SKILLS_ROOT, WorkspaceSkillSource
from rqark_sandbox.tools import WORKSPACE_TOOLS, swap_tools
from rqark_sandbox.tools.skill import Skill


class Result:
    def __init__(self, stdout: str = '', exit_code: int = 0):
        self.stdout = stdout
        self.stderr = ''
        self.exit_code = exit_code


class FakeWorkspace:
    container_name = 'rqark-user-u1-workspace'
    workdir = '/workspace/repo'

    def __init__(self, listing: str = '', files: dict | None = None):
        self.listing = listing
        self.files = files or {}
        self.scripts: list[str] = []

    async def shell(self, command, cwd=None, timeout=60, interpreter='/bin/sh'):
        return self.run_shell(command)

    def run_shell(self, command, cwd=None, timeout=60, interpreter='/bin/sh'):
        self.scripts.append(command)
        if command.startswith('find'):
            return Result(self.listing)
        for path, text in self.files.items():
            if path in command:
                return Result(text)
        return Result()

    def to_container_path(self, path, default='.'):
        return f'{self.workdir}/{path or default}'


LISTING = '/workspace/.rqark/skills/pdf-forms\x001700000000.0\x00120\x00'
SKILL_MD = '---\nname: pdf-forms\ndescription: fill and flatten AcroForm PDFs\n---\n\n# Fill a form\n'


def workspace(**kwargs) -> FakeWorkspace:
    return FakeWorkspace(LISTING, {'/workspace/.rqark/skills/pdf-forms/SKILL.md': SKILL_MD}, **kwargs)


async def test_the_prompt_lists_the_skills_of_the_container():
    text = await SkillsPrompt(workspace()).get_messages()
    assert text == '## Skills\n\n- pdf-forms: fill and flatten AcroForm PDFs'


async def test_the_prompt_is_none_when_the_container_has_no_skills():
    assert await SkillsPrompt(FakeWorkspace()).get_messages() is None


async def test_the_tool_returns_the_container_directory():
    result = await Skill(workspace()).run(name='pdf-forms')
    assert '# Fill a form' in result
    assert 'Skill directory: /workspace/.rqark/skills/pdf-forms' in result


async def test_the_tool_reports_an_unknown_name_as_an_error():
    assert await Skill(workspace()).run(name='nope') == "Error: unknown skill 'nope'"


def test_the_skill_tool_is_registered_for_swap():
    assert WORKSPACE_TOOLS['skill'] is Skill
    tools = swap_tools([Skill(FakeWorkspace())], workspace())
    assert isinstance(tools[0], Skill)


def test_an_image_digest_wins_over_its_tag():
    assert image_ref('ghcr.io/x/y', 'sha256:abc') == 'ghcr.io/x/y@sha256:abc'
    assert image_ref('ghcr.io/x/y', '') == 'ghcr.io/x/y'


def test_a_workspace_without_an_image_uses_the_default():
    from rqark_sandbox import config

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(config, 'DEFAULT_IMAGE', 'ghcr.io/x/y')
        patch.setattr(config, 'DEFAULT_IMAGE_DIGEST', '')
        from rqark_sandbox.workspace import Workspace

        assert Workspace('u1').image == 'ghcr.io/x/y'


def test_the_source_reports_the_container_root_and_its_own_cache_space():
    source = WorkspaceSkillSource(workspace())

    assert source.source == 'sandbox'
    assert source.root == SKILLS_ROOT
    assert source.token == 'sandbox:rqark-user-u1-workspace'
    assert [row[0] for row in source.dirs()] == ['pdf-forms']


def test_a_root_that_is_not_there_lists_nothing():
    class Missing(FakeWorkspace):
        def run_shell(self, command, cwd=None, timeout=60, interpreter='/bin/sh'):
            return Result('', exit_code=1)

    assert WorkspaceSkillSource(Missing()).dirs() == []


def test_the_default_image_is_pinned_by_digest():
    from rqark_sandbox import config
    from rqark_sandbox.workspace import Workspace

    image = Workspace('u1').image

    assert image.startswith(config.DEFAULT_IMAGE + '@sha256:')


def test_swapping_an_agent_offers_the_skills_of_the_container():
    from rqark_app.config.default import AGENTS

    from rqark_sandbox import swap_agent

    agent = swap_agent(AGENTS[0], workspace())

    assert 'SkillsPrompt' in [type(prompt).__name__ for prompt in agent.prompts]
    assert 'skill' in [tool.name for tool in agent.tools]


def test_offering_skills_twice_does_not_duplicate_them():
    from rqark_app.config.default import AGENTS

    from rqark_sandbox import swap_agent

    once = swap_agent(AGENTS[0], workspace())
    twice = swap_agent(once, workspace())

    assert [type(prompt).__name__ for prompt in twice.prompts].count('SkillsPrompt') == 1
    assert [tool.name for tool in twice.tools].count('skill') == 1


def test_drop_skills_leaves_an_agent_without_them():
    from rqark_app.config.default import AGENTS

    from rqark_sandbox import drop_skills, offer_skills

    prompts, tools = offer_skills(AGENTS[0].prompts, AGENTS[0].tools, workspace())
    dropped_prompts, dropped_tools = drop_skills(prompts, tools)

    assert 'SkillsPrompt' not in [type(prompt).__name__ for prompt in dropped_prompts]
    assert 'skill' not in [tool.name for tool in dropped_tools]
