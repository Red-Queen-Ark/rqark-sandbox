# Architecture Overview

`rqark-sandbox` is a Python library that provides a Docker-based workspace for `rqark-app` agents. Each user gets a named container with a persistent volume, and the agent's host-side file, shell, git and skill tools are swapped for workspace-backed versions confined to `/workspace`, together with the prompts that describe that container to the model.

## 1. Project Structure

```
rqark-sandbox/
├── .github/workflows/image.yml      # Publishes the multi-arch sandbox image to GHCR on v* tags
├── .gitea/workflows/pypi-hub.yaml   # Publishes the package to PyPI on v* tags
├── AGENTS.md                        # Repository agent/contributor rules
├── CONTRIBUTING.md                  # Commit, branch, PR and release conventions
├── README.md                        # Package overview and quick start
├── pyproject.toml                   # Metadata, dependencies, build and tool config
├── docker/
│   └── Dockerfile                   # Ubuntu-based sandbox container image
├── src/rqark_sandbox/
│   ├── __init__.py                  # Public exports: Workspace, swap_agent, swap_prompts, swap_tools, skills helpers
│   ├── config.py                    # Environment settings and image/digest resolution
│   ├── project.py                   # Project loading from data cloud
│   ├── skills.py                    # drop_skills / offer_skills
│   ├── workspace.py                 # Workspace: container lifecycle, file I/O, shell exec, redaction
│   ├── worktree.py                  # git worktrees: add, ensure, remove, list, is_repository
│   ├── prompts/                     # Sandbox prompt replacements and PROMPTS registry
│   └── tools/
│       ├── __init__.py              # WORKSPACE_TOOLS registry, build_workspace_tools, swap_tools
│       ├── base.py                  # WorkspaceTool base class
│       └── git/                     # GIT_TOOLS registry and gitea/github/gitlab adapters
└── tests/                           # pytest suite for workspace, skills, project and document conversion
```

## 2. High-Level System Diagram

```
+---------------------------------------------------------------+
|                        Host process                           |
|                                                               |
|  rqark-app agent (BaseAgent)                                  |
|        |                                                      |
|        | swap_agent(agent, workspace)                         |
|        v                                                      |
|  +---------------------------------------------------------+  |
|  | rqark-sandbox                                           |  |
|  |  - swap_prompts()  -> AgentsMd/GitProject/Platform/     |  |
|  |                       Skills/Workspace prompts           |  |
|  |  - swap_tools()    -> exec, read_file, write_file,      |  |
|  |                       edit_file, grep, list_dir,         |  |
|  |                       convert_document, skill, git tools |  |
|  |  - offer_skills()                                       |  |
|  |  - Workspace (docker-py)                                |  |
|  +-----------------------+---------------------------------+  |
|                          | Docker socket / Docker API          |
+--------------------------|------------------------------------+
                           v
              +-----------------------------------+
              | Per-user Docker resources          |
              |  - container: rqark-user-<slug>-workspace
              |  - volume:    rqark-user-<slug>    |
              |  - network:   rqark-user-<slug>-net|
              |  - WORKDIR:   /workspace           |
              |  - skills:    /workspace/.rqark/skills
              |  - repos:     /workspace/repos     |
              +-----------------------------------+

           Data flow:
           Agent tool call -> Workspace (docker exec / put_archive / get_archive)
                           -> container filesystem under /workspace
           Project lookup  -> RQArkDataCloudClient (rqark-app) -> project_path -> Workspace.subdir
           Skills          -> /workspace/.rqark/skills -> SkillLoader -> SkillsPrompt / skill tool
```

## 3. Core Components

### 3.1 Workspace (`rqark_sandbox.workspace`)

- **Description:** Container lifecycle and filesystem/shell abstraction for a single user. Creates and manages the per-user container, volume and bridge network; implements file read/write, stat, list_dir, path completion, archive/zip export, staged upload and capped download; runs shell commands through Docker exec with an output cap; validates paths so nothing escapes `/workspace`; detects sensitive files and redacts credential-like content.
- **Technologies:** Python, `docker` Python SDK (docker-py), `asyncio.to_thread`, `tarfile`, `zipfile`, `threading`.
- **Deployment:** Library code used in the host process; requires access to the Docker socket and a locally available or pullable image.

Workspace defaults and constraints observed in code:

| Property | Default / Value |
| --- | --- |
| `WORKDIR` | `/workspace` |
| Container name | `rqark-user-<slug>-workspace` |
| Volume name | `rqark-user-<slug>` |
| Network name | `rqark-user-<slug>-net` |
| Memory | `1g` (mem_limit and memswap_limit) |
| CPU | `nano_cpus=1_000_000_000` |
| PIDs limit | `256` |
| Capabilities | `cap_drop=['ALL']`, optional `cap_add` |
| Security opts | `no-new-privileges` |
| Network default | per-user bridge network |
| Shell timeout | default `60` seconds |
| Max file size | `WORKSPACE_MAX_BYTES` (default `104857600`) |
| Shell output cap | `WORKSPACE_SHELL_MAX_BYTES` (default `8388608`) |
| Redaction read limit | `REDACT_MAX_BYTES` = 4 MiB |

### 3.2 Tools (`rqark_sandbox.tools`)

- **Description:** Workspace-backed replacements for host tools. `swap_tools` re-creates tools whose names match `WORKSPACE_TOOLS` or `GIT_TOOLS`, recurses into `SubAgent` tools, and leaves unknown tools unchanged.
- **Tools shipped:** `exec`, `read_file`, `write_file`, `edit_file`, `grep`, `list_dir`, `convert_document`, `skill`, plus `gitea`, `github`, `gitlab` git tools.
- **Technologies:** `rqark-core` tool/prompt types (`BaseTool`, `SubAgent`), `rqark-core` git tool base class (`rqark_core.tools.git.base_git.BaseGitTool`, subclassed by `SandboxGitTool`).
- **Deployment:** Loaded on the host and executed against the user's sandbox.

Notable behaviours:
- `exec`: default timeout 60s, max timeout 300s, max command length 2000 chars.
- `read_file`: default line limit 2000, returns 1-indexed numbered lines, UTF-8 decode required.
- `convert_document`: supports `.docx` and `.pdf`, max source size 32 MiB, writes a `.md` file next to the original.
- Git tools: support accounts/repos via rqark-core git tool bases; `clone_repo` clones into `/workspace/repos/<repo>` with a 120-second timeout and redacts the access token from error output.

### 3.3 Prompts (`rqark_sandbox.prompts`)

- **Description:** Sandbox-aware prompt replacements. `swap_prompts` replaces known prompt classes by type name using the `PROMPTS` registry.
- **Prompts:**
  - `AgentsMdPrompt` (priority 50): injects `AGENTS.md` from the workspace.
  - `GitProjectPrompt` (priority 70): injects branch, HEAD, working tree status and last 10 commits when the workspace root is a git project.
  - `PlatformPrompt` (priority 30): states the model runs on Linux in a Docker container with `/bin/sh`.
  - `SkillsPrompt` (priority 55): lists skills available under `/workspace/.rqark/skills`.
  - `WorkspacePrompt`: `rqark-core` `WorkspacePrompt` bound to `workspace.workdir`.
- **Technologies:** `rqark-core` `BasePrompt`/`PromptContext`.
- **Deployment:** Constructed and injected in the host process by `swap_agent`.

### 3.4 Skills (`rqark_sandbox.skills`, `rqark_sandbox.skill_source`)

- **Description:** Skills are stored in the volume root at `/workspace/.rqark/skills` so they survive project switches and container rebuilds. `WorkspaceSkillSource` lists and reads `SKILL.md` files via the workspace shell. `drop_skills` and `offer_skills` remove or add the `SkillsPrompt` and `skill` tool. `swap_agent` orchestrates prompt/tool swapping and skill offering.
- **Technologies:** `rqark-app` `SkillLoader`/`SKILL_FILE`, workspace shell execution.
- **Deployment:** Host process, operating on files inside the container.

### 3.5 Project loading (`rqark_sandbox.project`)

- **Description:** `load_project(client, project_id, session_id)` fetches a project from `RQArkDataCloudClient.get_project`. A 404 is treated as no project (returns `None`, logs a warning) so a turn runs at the volume root. `project_subdir` returns `project.get('project_path')`, which the workspace validates before use.
- **Technologies:** `rqark-app` data cloud client.
- **Deployment:** Host process.

### 3.5b Git worktrees (`rqark_sandbox.worktree`)

- **Description:** Gives each task run its own git checkout. `is_repository(workspace, repo)` checks that the named directory is the top of a working tree; `add_worktree(workspace, repo, name)` runs `git worktree add` to put a checkout at `/workspace/.rqark/worktrees/<name>` on branch `rqark/<name>`, reusing the branch (and a live worktree already at that path) when they exist, and refusing a repository anchored at the workspace root where there is nowhere to put one; `ensure_worktree` does the repository check and the add in one call, returning the workspace subdir or `None`; `remove_worktree` removes the checkout and its registration while keeping the branch, leaving a dirty tree alone unless forced; `list_worktrees` returns every path git lists for the repo; `reap_worktrees(workspace, repo, max_age, skip=...)` removes the stale, clean worktrees under `.rqark/worktrees` and returns the removed and kept names, keeping any name in `skip`; `running_sandbox_users()` lists the users whose sandbox containers are running on this host.
- **Technologies:** container `git`, `Workspace.shell`, per-container `asyncio.Lock`, docker-py container listing.
- **Deployment:** Host process. The runner calls `ensure_worktree` before `swap_agent` and `remove_worktree` in `finally`; `rqark-task`'s reaper calls `reap_worktrees` for each running sandbox.

### 3.6 Configuration (`rqark_sandbox.config`)

- **Description:** Reads environment variables and resolves the image reference with an optional sha256 digest (digest wins over tag).
- **Environment variables:**

| Variable | Default | Meaning |
| --- | --- | --- |
| `WORKSPACE_MAX_BYTES` | `104857600` | Largest file the workspace will read or write |
| `WORKSPACE_SHELL_MAX_BYTES` | `8388608` | stdout/stderr cap for one shell call |
| `SANDBOX_IMAGE` | `ghcr.io/red-queen-ark/rqark-sandbox` | Image a new container starts from |
| `SANDBOX_IMAGE_DIGEST` | sha256 digest pinned in `rqark_sandbox/config.py` | Digest appended to the image reference; overridable via the environment, and the digest wins over the tag |

- `Workspace(user_id, image=...)` takes an image argument that overrides the environment.

### 3.7 Sandbox Image (`docker/Dockerfile`)

- **Description:** Ubuntu base image containing agent tooling: `git`, `jq`, `less`, `zip`, `unzip`, `ripgrep`, `build-essential`, `libffi-dev`, `libssl-dev`, `python3`, `python3-venv`, `tini`, `uv` with Python, Node.js, and Bun. Sets `git config --system safe.directory '*'`, `WORKDIR /workspace`, entrypoint `/usr/bin/tini --`, command `sleep infinity`.
- **Technologies:** Docker, Ubuntu, uv, Node.js, Bun.
- **Deployment:** Published to GHCR as `ghcr.io/<owner>/rqark-sandbox` by `.github/workflows/image.yml`.

## 4. Data Stores

- **Docker volume `rqark-user-<slug>`:** mounted rw at `/workspace` inside the container. Holds all user workspace files, projects, cloned repositories under `/workspace/repos`, temporary staging under `/workspace/.rqark-tmp`, and skills under `/workspace/.rqark/skills`.
- **Docker container `rqark-user-<slug>-workspace`:** runtime state; created with `sleep infinity` and restarted/recreated as needed.
- **Docker bridge network `rqark-user-<slug>-net`:** per-user network (default when no network is specified).
- **No external database in this repository:** project metadata is fetched from the external rqark data cloud service (see Section 5).

## 5. External Integrations / APIs

- **Docker Engine API** via `docker.from_env()` (host Docker socket).
- **RQArkDataCloudClient** (`rqark-app`): `get_project(project_id)` for project lookup; `DataCloudError` with 404 handled as no project.
- **Git hosting APIs:** GitHub, Gitea and GitLab through `rqark-core` git tool base classes (`rqark_core.tools.git.base_git.BaseGitTool`), executed inside the sandbox; `git clone` to `/workspace/repos/<repo>`.
- **Container registry:** `ghcr.io/red-queen-ark/rqark-sandbox` for the sandbox image.
- **PyPI:** package `rqark-sandbox`.
- **Upstream packages:** `docker`, `rqark-app`, `rqark-core`.

## 6. Deployment & Infrastructure

- **Cloud provider:** TBD (not stated in the repository). Container registry is GitHub Container Registry (`ghcr.io`).
- **CI/CD (GitHub Actions - `.github/workflows/image.yml`):** on `v*` tags or manual dispatch, builds `docker/Dockerfile` for `linux/amd64` and `linux/arm64`, pushes by digest, then creates and verifies a multi-arch manifest with semver tags `{{version}}` and `{{major}}.{{minor}}`, and prints the digest to pin as `SANDBOX_IMAGE_DIGEST`.
- **CI/CD (Gitea Actions - `.gitea/workflows/pypi-hub.yaml`):** on `v*` tags or manual dispatch, installs uv and the project's Python version, runs `uv build` and `uv publish` to PyPI using `secrets.PYPI_API_TOKEN`.
- **Release process:** per `CONTRIBUTING.md`, SemVer, tags `vX.Y.Z` on `main`, pre-release flag for pre-1.0 releases, release notes grouped Added/Changed/Fixed/Removed.
- **Monitoring:** TBD (none found in the repository).

## 7. Security Considerations

- **Authentication:** The sandbox image does not carry user credentials. Git tool tokens are passed into the git tool instances on the host (via `BaseGitTool` parameters) and used for operations inside the sandbox; error output from `clone_repo` replaces the access token with `***`.
- **Authorization / isolation:**
  - Containers drop all capabilities (`cap_drop=['ALL']`), with optional explicit `cap_add`, and set `no-new-privileges`.
  - Resource limits: memory `1g`, `nano_cpus=1_000_000_000`, `pids_limit=256`.
  - Per-user container, volume and bridge network named from a sanitized user slug (hash-suffixed when sanitization changes the value).
  - Path confinement: `api_path`, `to_container_path`, `resolve` (via `realpath -e`) and `_clean_subdir` reject absolute paths, `..`, NUL bytes, and symlink escapes outside `/workspace`; `_put_tree_at` validates every uploaded relative path.
  - Archive/upload size caps via `WORKSPACE_MAX_BYTES` and shell output cap via `WORKSPACE_SHELL_MAX_BYTES`; document conversion capped at 32 MiB.
- **Data Encryption:** TBD (no encryption logic in the repository). Credential redaction (`redact`) masks URL credentials and token/secret/password/key lines; `is_sensitive` flags `.env*`, `.git-credentials`, `.netrc`, `.npmrc`, `.pypirc`, `credentials`, `id_rsa*`, `id_ed25519*` and `.git/config`.
- **Key Security Tools/Practices:** `SANDBOX_IMAGE_DIGEST` pinning (sha256 digest overrides the tag), image built on a minimal apt package set, `git config --system safe.directory '*'`, secret handled via CI secret `PYPI_API_TOKEN`, `GITHUB_TOKEN` used for GHCR login.

## 8. Development & Testing Environment

- **Prerequisites:** Python (`.python-version`), `uv`, Docker daemon accessible to the host process, sandbox image available locally or on GHCR.
- **Local setup:**
  - `uv add rqark-sandbox` or `pip install rqark-sandbox`.
  - Build the image with `docker build -f docker/Dockerfile -t ghcr.io/red-queen-ark/rqark-sandbox .` (or pull from GHCR).
  - Quick start: create `Workspace('user-1', image=...)`, `await workspace.ensure()`, `swap_agent(Wednesday(), workspace)`.
- **Testing framework:** `pytest` (`testpaths = ["tests"]`, `asyncio_mode = "auto"`), `pytest-asyncio`; test files `test_convert_document.py`, `test_project.py`, `test_skills.py`, `test_workspace.py`, `test_worktree.py`, `test_worktree_reaper.py`.
- **Code quality tools:** `ruff` (line-length 240, single quotes, rules E/F/I/N/W, project Python target), `ty` (primary type checker, excludes tests), `pyright` and `mypy` (secondary), per `AGENTS.md`: `uv run ruff check --fix` and `uv run ty check --fix`, occasionally `uv run pyright` / `uv run mypy`.
- **Conventions:** No code comments allowed (`AGENTS.md`); commits follow `type(scope): subject`, merge commits only, no squash/rebase merge, no `git revert`; branch names `type/short-topic`; PRs with What/Why/Verify sections.

## 9. Project Identification

- **Project Name:** rqark-sandbox (Red Queen Ark Sandbox)
- **Primary Contact/Team:** TBD
- **License:** MIT

## 10. Glossary / Acronyms

| Term | Meaning |
| --- | --- |
| rqark | Red Queen Ark project ecosystem |
| rqark-core | Stateless AI engine library providing common agent tools and prompts |
| rqark-app | Stateful AI engine library wrapping rqark-core with sessions, agents, provider management and cloud client |
| rqark-data-cloud | Data layer service and identity source for the ecosystem |
| rqark-sandbox | This package: Docker workspace, file/shell/git tools and sandbox prompts |
| Workspace | Per-user Docker container + volume abstraction confined to `/workspace` |
| swap_agent | Function that replaces an agent's tools/prompts with workspace-backed versions and offers skills |
| slug | Sanitized identifier derived from `user_id`, used in container, volume and network names |
| GHCR | GitHub Container Registry |
| SKILL.md | Skill definition file located under a skill directory; loaded by the skills system |
| `/workspace/.rqark/skills` | Volume-root skills directory |
| PEP 758 | Python syntax allowing `except A, B:` without parentheses |
| TBD | To be determined |
