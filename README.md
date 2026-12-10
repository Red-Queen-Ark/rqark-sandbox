# rqark-sandbox

A docker workspace for `rqark-app` agents: file, shell and git tools that run inside a per-user container, plus the prompts that describe that container to the model.

## Why rqark-sandbox

`rqark-core` tools run in the host process. This one runs them next to the data: every user gets a named container with a mounted volume, and the agent's tools are swapped for workspace-backed versions that cannot leave `/workspace`.

## Installation

Requires Python 3.14+.

```bash
uv add rqark-sandbox
# or
pip install rqark-sandbox
```

## Quick Start

```python
from rqark_app.agent.agents import Wednesday
from rqark_sandbox import Workspace, swap_agent

workspace = Workspace('user-1', image='ubuntu:24.04')
await workspace.ensure()

agent = swap_agent(Wednesday(), workspace)
```

## What it ships

| Module | Contents |
| --- | --- |
| `rqark_sandbox.workspace` | `Workspace`: container lifecycle, file read/write, shell exec, archive, upload and download caps |
| `rqark_sandbox.project` | `load_project`: the project a session works in |
| `rqark_sandbox.tools` | `exec`, `read_file`, `write_file`, `edit_file`, `list_dir`, `grep`, `convert_document`, `skill` and the git tools |
| `rqark_sandbox.prompts` | `AgentsMdPrompt`, `GitProjectPrompt`, `PlatformPrompt`, `SkillsPrompt`, workspace prompt |
| `rqark_sandbox.swap_agent` | Replaces an agent's tools and prompts with the workspace-backed versions |

## Configuration

Environment variables read by the package:

| Variable | Default | Meaning |
| --- | --- | --- |
| `WORKSPACE_MAX_BYTES` | `104857600` | largest file the workspace will read or write |
| `WORKSPACE_SHELL_MAX_BYTES` | `8388608` | stdout and stderr cap for one shell call |
| `SANDBOX_IMAGE` | `ghcr.io/red-queen-ark/rqark-sandbox` | image a new container starts from |
| `SANDBOX_IMAGE_DIGEST` | the `0.2.0` digest | sha256 digest pinned onto that image; a digest wins over the tag |

`Workspace(user_id, image=...)` still takes an image as an argument and wins over both variables.

## Skills

Skills live at `/workspace/.rqark/skills`, the volume root, so they survive a project switch and a container rebuild. `SkillsPrompt` lists one line per skill; the `skill` tool returns the body and the directory inside the container, so `read_file` and `exec` reach the rest of the skill tree.

The host needs access to the docker socket, and the image must exist locally.
