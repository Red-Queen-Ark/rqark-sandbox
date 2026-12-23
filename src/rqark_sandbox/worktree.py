import asyncio
import logging
import math
import posixpath
import re
import shlex
import weakref
from collections.abc import Collection

from rqark_sandbox.workspace import ShellResult, Workspace, _clean_subdir, _client_instance

WORKTREES_DIR = '.rqark/worktrees'
WORKTREE_TIMEOUT = 120
_NAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$')
_locks: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[str, asyncio.Lock]] = weakref.WeakKeyDictionary()
logger = logging.getLogger(__name__)


class WorktreeError(Exception):
    pass


def _lock(name: str) -> asyncio.Lock:
    """A lock per container per event loop; a lock must not be shared across loops."""
    loop = asyncio.get_running_loop()
    locks = _locks.get(loop)
    if locks is None:
        locks = _locks[loop] = {}
    lock = locks.get(name)
    if lock is None:
        lock = locks[name] = asyncio.Lock()
    return lock


def _name(name: str) -> str:
    if not _NAME.match(name or '') or '..' in name:
        raise WorktreeError(f'invalid worktree name: {name!r}')
    return name


def _repo(workspace: Workspace, repo: str) -> str:
    try:
        cleaned = _clean_subdir(repo)
    except Exception as error:
        raise WorktreeError(f'invalid repository path: {repo}') from error
    if not cleaned:
        raise WorktreeError('a worktree needs a repository')
    return posixpath.join(Workspace.WORKDIR, cleaned)


def _target(workspace: Workspace, name: str) -> str:
    return posixpath.join(Workspace.WORKDIR, WORKTREES_DIR, _name(name))


def _inside(path: str, ancestor: str) -> bool:
    return path == ancestor or path.startswith(ancestor + '/')


async def _git(workspace: Workspace, repo: str, args: list[str]) -> ShellResult:
    return await workspace.shell(shlex.join(['git', '-C', repo, *args]), cwd=Workspace.WORKDIR, timeout=WORKTREE_TIMEOUT)


async def _toplevel(workspace: Workspace, repo: str) -> str | None:
    probe = await _git(workspace, repo, ['rev-parse', '--show-toplevel'])
    if probe.exit_code != 0:
        return None
    toplevel = probe.stdout.strip()
    return toplevel or None


async def _registered(workspace: Workspace, repo: str, target: str) -> bool:
    """Whether git lists a live worktree at target.

    The listing keeps entries whose directory is gone (marked prunable), so the
    directory itself is checked too: a stale entry must not be handed back as a
    working tree.
    """
    listed = await _git(workspace, repo, ['worktree', 'list', '--porcelain'])
    if listed.exit_code != 0:
        raise WorktreeError(f'cannot list worktrees: {listed.stderr.strip() or listed.stdout.strip()}')
    paths = [line[len('worktree ') :] for line in listed.stdout.splitlines() if line.startswith('worktree ')]
    if target not in paths:
        return False
    exists = await workspace.shell(f'[ -e {shlex.quote(target)} ]', cwd=Workspace.WORKDIR)
    return exists.exit_code == 0


async def is_repository(workspace: Workspace, repo: str) -> bool:
    """Whether repo is itself the top of a git working tree.

    A directory that merely sits inside some repository answers true to
    --is-inside-work-tree, so the top level is compared to the directory named.
    """
    repository = _repo(workspace, repo)
    toplevel = await _toplevel(workspace, repository)
    if toplevel is None:
        return False
    resolved = await workspace.shell(f'realpath -e -- {shlex.quote(repository)}', cwd=Workspace.WORKDIR)
    return resolved.exit_code == 0 and toplevel == resolved.stdout.strip()


async def list_worktrees(workspace: Workspace, repo: str) -> list[str]:
    """The worktree paths git knows about for repo, the main checkout included."""
    result = await _git(workspace, _repo(workspace, repo), ['worktree', 'list', '--porcelain'])
    if result.exit_code != 0:
        raise WorktreeError(f'cannot list worktrees: {result.stderr.strip() or result.stdout.strip()}')
    return [line[len('worktree ') :] for line in result.stdout.splitlines() if line.startswith('worktree ')]


async def add_worktree(workspace: Workspace, repo: str, name: str) -> str:
    """Adds a worktree of repo for one task and returns its workspace subdir.

    The checkout lives under WORKTREES_DIR beside the user's projects rather than
    inside the repository, so a search or a walk of the project cannot reach
    another task's files; a repository anchored at the workspace root therefore
    has nowhere to put one and is refused. Its branch is named after the
    worktree, and a branch that already exists is checked out again instead of
    failing, so a task whose worktree was removed resumes its own branch. A live
    worktree git already lists at the target path is reused as it stands.
    """
    repository = _repo(workspace, repo)
    target = _target(workspace, name)
    branch = f'rqark/{_name(name)}'
    toplevel = await _toplevel(workspace, repository)
    if toplevel is None:
        raise WorktreeError(f'not a git repository: {repo}')
    if _inside(target, toplevel):
        raise WorktreeError(f'repository at the workspace root has no room for a worktree: {repo}')
    async with _lock(f'worktree:{workspace.container_name}'):
        if await _registered(workspace, repository, target):
            return posixpath.relpath(target, Workspace.WORKDIR)
        exists = await workspace.shell(f'[ -e {shlex.quote(target)} ]', cwd=Workspace.WORKDIR)
        if exists.exit_code == 0:
            raise WorktreeError(f'worktree path already exists: {target}')
        made = await workspace.shell(f'mkdir -p -- {shlex.quote(posixpath.dirname(target))}', cwd=Workspace.WORKDIR)
        if made.exit_code != 0:
            raise WorktreeError(f'cannot create worktree directory: {made.stderr.strip()}')
        known = await _git(workspace, repository, ['rev-parse', '--verify', '--quiet', f'refs/heads/{branch}'])
        args = ['worktree', 'add', target, branch] if known.exit_code == 0 else ['worktree', 'add', '-b', branch, target, 'HEAD']
        added = await _git(workspace, repository, args)
        if added.exit_code != 0:
            raise WorktreeError(f'cannot add worktree: {added.stderr.strip() or added.stdout.strip()}')
    return posixpath.relpath(target, Workspace.WORKDIR)


async def ensure_worktree(workspace: Workspace, repo: str, name: str) -> str | None:
    """The worktree subdir for one task, or None when repo is not a repository."""
    if not await is_repository(workspace, repo):
        return None
    return await add_worktree(workspace, repo, name)


def running_sandbox_users() -> list[str]:
    """User ids of the sandbox containers that are running on this host.

    A stopped container's worktrees are left alone: touching one would wake the
    container for a sweep that can wait until the user's next run.
    """
    try:
        containers = _client_instance().containers.list(filters={'label': 'rqark.sandbox=1', 'status': 'running'})
    except Exception:
        logger.warning('cannot list running sandboxes', exc_info=True)
        return []
    users: list[str] = []
    for container in containers:
        user = (container.labels or {}).get('rqark.user')
        if user and user not in users:
            users.append(user)
    return users


async def _touched_since(workspace: Workspace, path: str, seconds: float) -> bool:
    minutes = max(1, math.ceil(seconds / 60))
    result = await workspace.shell(f'find {shlex.quote(path)} -mmin -{minutes} -print -quit', cwd=Workspace.WORKDIR)
    if result.exit_code != 0:
        return True
    return bool(result.stdout.strip())


async def _dirty(workspace: Workspace, path: str) -> bool:
    result = await _git(workspace, path, ['status', '--porcelain'])
    if result.exit_code != 0:
        return True
    return bool(result.stdout.strip())


async def reap_worktrees(workspace: Workspace, repo: str, max_age: float, *, skip: Collection[str] = ()) -> tuple[list[str], list[str]]:
    """Removes the stale, clean worktrees under WORKTREES_DIR and returns both lists.

    A worktree touched within max_age is kept: a running run's checkout must not
    be pulled out from under it. A stale worktree with uncommitted changes is
    kept as well, because a dirty tree is work nobody has committed yet. A name
    in skip is kept too, which is how a caller protects the sessions that are
    live right now. A registration whose directory is already gone is removed
    and pruned. The main checkout and anything outside WORKTREES_DIR are never
    touched. Returns (removed names, kept names).
    """
    protected = set(skip)
    root = posixpath.join(Workspace.WORKDIR, WORKTREES_DIR)
    removed: list[str] = []
    kept: list[str] = []
    for path in await list_worktrees(workspace, repo):
        if path == root or posixpath.dirname(path) != root:
            continue
        name = posixpath.basename(path)
        if name in protected:
            kept.append(name)
            continue
        exists = await workspace.shell(f'[ -e {shlex.quote(path)} ]', cwd=Workspace.WORKDIR)
        if exists.exit_code == 0 and (await _touched_since(workspace, path, max_age) or await _dirty(workspace, path)):
            kept.append(name)
            continue
        try:
            await remove_worktree(workspace, repo, name, force=True)
        except WorktreeError:
            kept.append(name)
            continue
        removed.append(name)
    await _git(workspace, _repo(workspace, repo), ['worktree', 'prune'])
    return removed, kept


async def remove_worktree(workspace: Workspace, repo: str, name: str, *, force: bool = False) -> None:
    """Removes a worktree's directory and registration; its branch is kept.

    A worktree with uncommitted changes is only removed when force is set;
    otherwise git refuses and WorktreeError carries its reason, so a run's
    unsaved work is never thrown away by the cleanup that follows it.
    """
    repository = _repo(workspace, repo)
    target = _target(workspace, name)
    async with _lock(f'worktree:{workspace.container_name}'):
        args = ['worktree', 'remove'] + (['--force'] if force else []) + [target]
        removed = await _git(workspace, repository, args)
        if removed.exit_code == 0:
            await _git(workspace, repository, ['worktree', 'prune'])
        if removed.exit_code != 0:
            raise WorktreeError(f'cannot remove worktree: {removed.stderr.strip() or removed.stdout.strip()}')
