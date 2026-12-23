from rqark_app.types.agent import BaseAgent

from rqark_sandbox.prompts import swap_prompts
from rqark_sandbox.skills import drop_skills, offer_skills
from rqark_sandbox.tools import swap_tools
from rqark_sandbox.workspace import FileMissingError, IsDirectoryError, PathOutsideWorkspaceError, ShellResult, Workspace, WorkspaceError
from rqark_sandbox.worktree import WorktreeError, add_worktree, ensure_worktree, is_repository, list_worktrees, reap_worktrees, remove_worktree, running_sandbox_users

__all__ = ['FileMissingError', 'IsDirectoryError', 'PathOutsideWorkspaceError', 'ShellResult', 'Workspace', 'WorkspaceError', 'WorktreeError', 'add_worktree', 'drop_skills', 'ensure_worktree', 'is_repository', 'list_worktrees', 'offer_skills', 'reap_worktrees', 'remove_worktree', 'running_sandbox_users', 'swap_agent', 'swap_prompts', 'swap_tools']


def swap_agent(agent: BaseAgent, workspace: Workspace) -> BaseAgent:
    prompts = swap_prompts(agent.prompts, workspace)
    tools = swap_tools(agent.tools, workspace)
    agent.prompts, agent.tools = offer_skills(prompts, tools, workspace)
    return agent
