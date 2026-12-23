import pytest

from rqark_sandbox import worktree as worktree_module
from rqark_sandbox.workspace import ShellResult, Workspace
from rqark_sandbox.worktree import reap_worktrees as reaper

REPO = '/workspace/repos/me/project'
STALE = '/workspace/.rqark/worktrees/run-old'
FRESH = '/workspace/.rqark/worktrees/run-new'
DIRTY = '/workspace/.rqark/worktrees/run-dirty'


def result(exit_code: int = 0, stdout: str = '', stderr: str = '') -> ShellResult:
    return ShellResult(exit_code, stdout, stderr)


class FakeWorkspace(Workspace):
    def __init__(self, answers: dict[str, ShellResult] | None = None):
        super().__init__('u1')
        self.answers = answers or {}
        self.commands: list[str] = []

    async def shell(self, command, cwd=None, timeout=60, interpreter='/bin/sh'):
        self.commands.append(command)
        for needle, answer in self.answers.items():
            if needle in command:
                return answer
        return result(1, '', 'unexpected command')


async def test_the_reaper_removes_only_the_stale_clean_worktrees():
    workspace = FakeWorkspace(
        {
            'worktree list --porcelain': result(0, f'worktree {REPO}\n\nworktree {STALE}\n\nworktree {FRESH}\n\nworktree {DIRTY}\n'),
            f'[ -e {STALE} ]': result(0),
            f'[ -e {FRESH} ]': result(0),
            f'[ -e {DIRTY} ]': result(0),
            f'find {STALE}': result(0, ''),
            f'find {FRESH}': result(0, f'{FRESH}\n'),
            f'find {DIRTY}': result(0, ''),
            f'-C {STALE} status --porcelain': result(0, ''),
            f'-C {DIRTY} status --porcelain': result(0, ' M f.txt\n'),
            f'worktree remove --force {STALE}': result(0),
            'worktree prune': result(0),
        }
    )

    removed, kept = await reaper(workspace, 'repos/me/project', 3600)

    assert removed == ['run-old']
    assert kept == ['run-new', 'run-dirty']


async def test_the_reaper_leaves_worktrees_outside_its_directory_alone():
    workspace = FakeWorkspace({'worktree list --porcelain': result(0, f'worktree {REPO}\n\nworktree /workspace/other\n')})

    removed, kept = await reaper(workspace, 'repos/me/project', 3600)

    assert removed == []
    assert kept == []
    assert not any('worktree remove' in command for command in workspace.commands)


async def test_a_worktree_whose_age_cannot_be_read_is_kept():
    workspace = FakeWorkspace({'worktree list --porcelain': result(0, f'worktree {STALE}\n'), f'find {STALE}': result(1, '', 'find: permission denied\n')})

    removed, kept = await reaper(workspace, 'repos/me/project', 3600)

    assert removed == []
    assert kept == ['run-old']


async def test_a_worktree_that_cannot_be_removed_is_kept():
    workspace = FakeWorkspace(
        {
            'worktree list --porcelain': result(0, f'worktree {STALE}\n'),
            f'[ -e {STALE} ]': result(0),
            f'find {STALE}': result(0, ''),
            f'-C {STALE} status --porcelain': result(0, ''),
            f'worktree remove --force {STALE}': result(128, '', 'fatal: cannot remove\n'),
        }
    )

    removed, kept = await reaper(workspace, 'repos/me/project', 3600)

    assert removed == []
    assert kept == ['run-old']


def test_the_running_sandboxes_name_their_users(monkeypatch):
    class Container:
        def __init__(self, user):
            self.labels = {'rqark.sandbox': '1', 'rqark.user': user}

    class Containers:
        @staticmethod
        def list(filters):
            assert filters['status'] == 'running'
            return [Container('u1'), Container('u2'), Container('u1')]

    class Client:
        containers = Containers

    monkeypatch.setattr(worktree_module, '_client_instance', lambda: Client())

    assert worktree_module.running_sandbox_users() == ['u1', 'u2']


def test_a_docker_that_cannot_be_reached_names_no_users(monkeypatch):
    def broken():
        raise RuntimeError('no docker')

    monkeypatch.setattr(worktree_module, '_client_instance', broken)

    assert worktree_module.running_sandbox_users() == []


@pytest.mark.parametrize('age', [0, 1, 60])
async def test_the_reaper_never_rmdirs_the_worktrees_root(age):
    workspace = FakeWorkspace({'worktree list --porcelain': result(0, 'worktree /workspace/.rqark/worktrees\n')})

    assert await reaper(workspace, 'repos/me/project', age) == ([], [])


async def test_a_registration_whose_directory_is_gone_is_removed_and_pruned():
    workspace = FakeWorkspace(
        {
            'worktree list --porcelain': result(0, f'worktree {STALE}\n'),
            f'[ -e {STALE} ]': result(1),
            f'worktree remove --force {STALE}': result(0),
            'worktree prune': result(0),
        }
    )

    removed, kept = await reaper(workspace, 'repos/me/project', 3600)

    assert removed == ['run-old']
    assert kept == []
    assert any('worktree prune' in command for command in workspace.commands)


async def test_a_nested_path_outside_the_worktrees_root_is_left_alone():
    workspace = FakeWorkspace({'worktree list --porcelain': result(0, f'worktree {STALE}/deep\n')})

    removed, kept = await reaper(workspace, 'repos/me/project', 3600)

    assert removed == []
    assert kept == []
    assert not any('worktree remove' in command for command in workspace.commands)


async def test_a_skipped_worktree_is_kept_however_stale_it_is():
    workspace = FakeWorkspace(
        {
            'worktree list --porcelain': result(0, f'worktree {STALE}\n'),
            f'[ -e {STALE} ]': result(0),
            f'find {STALE}': result(0, ''),
            f'-C {STALE} status --porcelain': result(0, ''),
        }
    )

    removed, kept = await reaper(workspace, 'repos/me/project', 3600, skip={'run-old'})

    assert removed == []
    assert kept == ['run-old']
    assert not any('worktree remove' in command for command in workspace.commands)
