import pytest

from rqark_sandbox.workspace import ShellResult, Workspace
from rqark_sandbox.worktree import WorktreeError, add_worktree, ensure_worktree, is_repository, list_worktrees, remove_worktree

REPO = '/workspace/repos/me/project'
TARGET = '/workspace/.rqark/worktrees/run-1'


def result(exit_code: int = 0, stdout: str = '', stderr: str = '') -> ShellResult:
    return ShellResult(exit_code, stdout, stderr)


class FakeWorkspace(Workspace):
    def __init__(self, answers: dict[str, ShellResult] | None = None, **kwargs):
        super().__init__('u1', **kwargs)
        self.answers = answers or {}
        self.commands: list[str] = []

    async def shell(self, command, cwd=None, timeout=60, interpreter='/bin/sh'):
        self.commands.append(command)
        for needle, answer in self.answers.items():
            if needle in command:
                return answer
        return result(1, '', 'unexpected command')


async def test_a_repository_is_a_directory_that_is_the_top_of_a_work_tree():
    workspace = FakeWorkspace({'--show-toplevel': result(0, REPO + '\n'), 'realpath -e': result(0, REPO + '\n')})

    assert workspace.WORKDIR == '/workspace'
    assert await is_repository(workspace, 'repos/me/project') is True


async def test_a_plain_directory_is_not_a_repository():
    workspace = FakeWorkspace({'--show-toplevel': result(128, '', 'fatal: not a git repository\n')})

    assert await is_repository(workspace, 'repos/me/project') is False


async def test_a_directory_inside_a_repository_is_not_the_repository():
    workspace = FakeWorkspace({'--show-toplevel': result(0, REPO + '\n'), 'realpath -e': result(0, REPO + '/src\n')})

    assert await is_repository(workspace, 'repos/me/project/src') is False


async def test_a_worktree_is_added_beside_the_projects_not_inside_them():
    workspace = FakeWorkspace(
        {
            '--show-toplevel': result(0, REPO + '\n'),
            'worktree list --porcelain': result(0, f'worktree {REPO}\nHEAD abc\n'),
            '[ -e': result(1),
            'mkdir -p': result(0),
            'rev-parse --verify --quiet refs/heads/rqark/run-1': result(1),
            'worktree add': result(0),
        }
    )

    subdir = await add_worktree(workspace, 'repos/me/project', 'run-1')

    assert subdir == '.rqark/worktrees/run-1'
    added = next(command for command in workspace.commands if 'worktree add' in command)
    assert added.endswith("worktree add -b rqark/run-1 /workspace/.rqark/worktrees/run-1 HEAD")
    assert '/workspace/repos/me/project' in added


async def test_a_branch_that_already_exists_is_checked_out_again():
    workspace = FakeWorkspace(
        {
            '--show-toplevel': result(0, REPO + '\n'),
            'worktree list --porcelain': result(0, f'worktree {REPO}\nHEAD abc\n'),
            '[ -e': result(1),
            'mkdir -p': result(0),
            'rev-parse --verify --quiet refs/heads/rqark/run-1': result(0),
            'worktree add': result(0),
        }
    )

    await add_worktree(workspace, 'repos/me/project', 'run-1')

    added = next(command for command in workspace.commands if 'worktree add' in command)
    assert "worktree add /workspace/.rqark/worktrees/run-1 rqark/run-1" in added


async def test_a_worktree_git_already_lists_is_reused():
    workspace = FakeWorkspace(
        {
            '--show-toplevel': result(0, REPO + '\n'),
            'worktree list --porcelain': result(0, f'worktree {TARGET}\nHEAD abc\n'),
            '[ -e': result(0),
        }
    )

    assert await add_worktree(workspace, 'repos/me/project', 'run-1') == '.rqark/worktrees/run-1'
    assert not any('worktree add' in command for command in workspace.commands)


async def test_a_stale_worktree_entry_whose_directory_is_gone_is_not_reused():
    workspace = FakeWorkspace(
        {
            '--show-toplevel': result(0, REPO + '\n'),
            'worktree list --porcelain': result(0, f'worktree {TARGET}\nHEAD abc\nprunable gitdir file points to non-existent location\n'),
            '[ -e': result(1),
            'mkdir -p': result(0),
            'rev-parse --verify --quiet refs/heads/rqark/run-1': result(1),
            'worktree add': result(0),
        }
    )

    assert await add_worktree(workspace, 'repos/me/project', 'run-1') == '.rqark/worktrees/run-1'
    assert any('worktree add' in command for command in workspace.commands)


async def test_an_occupying_directory_stops_the_add():
    workspace = FakeWorkspace(
        {
            '--show-toplevel': result(0, REPO + '\n'),
            'worktree list --porcelain': result(0, f'worktree {REPO}\nHEAD abc\n'),
            '[ -e': result(0),
        }
    )

    with pytest.raises(WorktreeError, match='already exists'):
        await add_worktree(workspace, 'repos/me/project', 'run-1')


async def test_a_directory_that_is_not_a_repository_gets_no_worktree():
    workspace = FakeWorkspace({'--show-toplevel': result(128, '', 'fatal: not a git repository\n')})

    assert await ensure_worktree(workspace, 'repos/me/project', 'run-1') is None


async def test_the_root_repository_has_no_room_for_a_worktree():
    workspace = FakeWorkspace({'--show-toplevel': result(0, '/workspace\n')})

    with pytest.raises(WorktreeError, match='workspace root'):
        await add_worktree(workspace, 'repos/me/project', 'run-1')


async def test_a_failed_add_is_reported():
    workspace = FakeWorkspace(
        {
            '--show-toplevel': result(0, REPO + '\n'),
            'worktree list --porcelain': result(0, f'worktree {REPO}\nHEAD abc\n'),
            '[ -e': result(1),
            'mkdir -p': result(0),
            'rev-parse --verify --quiet refs/heads/rqark/run-1': result(1),
            'worktree add': result(128, '', 'fatal: invalid reference: HEAD\n'),
        }
    )

    with pytest.raises(WorktreeError, match='invalid reference'):
        await add_worktree(workspace, 'repos/me/project', 'run-1')


async def test_a_name_that_cannot_be_a_branch_is_refused():
    workspace = FakeWorkspace({'--show-toplevel': result(0, REPO + '\n')})

    for name in ['', '../escape', 'a b', 'a/b', '-x', '..']:
        with pytest.raises(WorktreeError, match='invalid worktree name'):
            await add_worktree(workspace, 'repos/me/project', name)


async def test_a_worktree_needs_a_repository_path():
    workspace = FakeWorkspace()

    with pytest.raises(WorktreeError, match='needs a repository'):
        await add_worktree(workspace, '', 'run-1')


async def test_a_worktree_removal_keeps_a_dirty_tree_unless_forced():
    workspace = FakeWorkspace({'worktree remove': result(128, '', 'error: the worktree has local modifications\n')})

    with pytest.raises(WorktreeError, match='local modifications'):
        await remove_worktree(workspace, 'repos/me/project', 'run-1')
    assert not any('--force' in command for command in workspace.commands)


async def test_a_forced_removal_prunes_the_registration():
    workspace = FakeWorkspace({'worktree remove': result(0)})

    await remove_worktree(workspace, 'repos/me/project', 'run-1', force=True)

    assert any('worktree remove --force /workspace/.rqark/worktrees/run-1' in command for command in workspace.commands)
    assert any('worktree prune' in command for command in workspace.commands)


async def test_listing_a_repository_worktrees_reads_the_porcelain_lines():
    workspace = FakeWorkspace(
        {
            'worktree list --porcelain': result(
                0,
                f'worktree {REPO}\nHEAD abc\n\nworktree {TARGET}\nHEAD def\nbranch refs/heads/rqark/run-1\n',
            )
        }
    )

    assert await list_worktrees(workspace, 'repos/me/project') == [REPO, TARGET]


async def test_a_listing_that_git_refuses_is_reported():
    workspace = FakeWorkspace({'worktree list --porcelain': result(128, '', 'fatal: not a git repository\n')})

    with pytest.raises(WorktreeError, match='cannot list worktrees'):
        await list_worktrees(workspace, 'repos/me/project')
