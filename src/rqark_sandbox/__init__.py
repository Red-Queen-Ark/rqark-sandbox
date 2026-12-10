from rqark_app.types.agent import BaseAgent

from rqark_sandbox.prompts import swap_prompts
from rqark_sandbox.skills import drop_skills, offer_skills
from rqark_sandbox.tools import swap_tools
from rqark_sandbox.workspace import FileMissingError, IsDirectoryError, PathOutsideWorkspaceError, ShellResult, Workspace, WorkspaceError

__all__ = ['FileMissingError', 'IsDirectoryError', 'PathOutsideWorkspaceError', 'ShellResult', 'Workspace', 'WorkspaceError', 'drop_skills', 'offer_skills', 'swap_agent', 'swap_prompts', 'swap_tools']


def swap_agent(agent: BaseAgent, workspace: Workspace) -> BaseAgent:
    prompts = swap_prompts(agent.prompts, workspace)
    tools = swap_tools(agent.tools, workspace)
    agent.prompts, agent.tools = offer_skills(prompts, tools, workspace)
    return agent
