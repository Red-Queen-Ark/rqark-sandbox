import shlex

from rqark_app.skills import SKILL_FILE

from rqark_sandbox.workspace import Workspace

SKILLS_ROOT = '/workspace/.rqark/skills'
SANDBOX_SOURCE = 'sandbox'


class WorkspaceSkillSource:
    """The skills root of a sandbox container, read through the workspace shell.

    It is a ``SkillSource``, so the scanning and the frontmatter parsing stay in
    ``rqark_app`` and this only answers how to list a directory and read a file.
    """

    def __init__(self, workspace: Workspace, root: str = SKILLS_ROOT):
        self.workspace = workspace
        self.root = root

    @property
    def source(self) -> str:
        return SANDBOX_SOURCE

    @property
    def token(self) -> str:
        """One cache space per container: two users share the same container path."""
        return f'{self.source}:{self.workspace.container_name}'

    def dirs(self) -> list[tuple[str, str, float, int]]:
        script = f"find {shlex.quote(self.root)} -mindepth 2 -maxdepth 2 -type f -name {shlex.quote(SKILL_FILE)} -printf '%h\\0%T@\\0%s\\0'"
        result = self.workspace.run_shell(script)
        if result.exit_code != 0:
            return []
        fields = result.stdout.split('\0')
        rows: list[tuple[str, str, float, int]] = []
        for index in range(0, len(fields) - 3, 3):
            directory, mtime, size = fields[index : index + 3]
            if not directory:
                continue
            try:
                rows.append((directory.rsplit('/', 1)[-1], directory, float(mtime), int(size)))
            except ValueError:
                continue
        rows.sort()
        return rows

    def read(self, directory: str) -> str:
        result = self.workspace.run_shell(f'cat -- {shlex.quote(f"{directory}/{SKILL_FILE}")}')
        if result.exit_code != 0:
            raise OSError(result.stderr.strip() or 'cannot read SKILL.md')
        return result.stdout
