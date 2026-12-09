import os


def _int_env(name: str, default: str) -> int:
    return int(os.getenv(name, default))


WORKSPACE_MAX_BYTES = _int_env('WORKSPACE_MAX_BYTES', str(100 * 1024 * 1024))
WORKSPACE_SHELL_MAX_BYTES = _int_env('WORKSPACE_SHELL_MAX_BYTES', str(8 * 1024 * 1024))

SKILLS_PATH = '/workspace/.rqark/skills'

DEFAULT_IMAGE = os.getenv('SANDBOX_IMAGE', 'ghcr.io/red-queen-ark/rqark-sandbox-skills')
DEFAULT_IMAGE_DIGEST = os.getenv('SANDBOX_IMAGE_DIGEST', '')


def image_ref(name: str | None = None, digest: str | None = None) -> str:
    """The image a new container starts from.

    A digest wins over a tag: a later push to the same tag cannot change what a
    container is created from. Deployments set both; nothing floats silently.
    """
    name = name or DEFAULT_IMAGE
    digest = DEFAULT_IMAGE_DIGEST if digest is None else digest
    if not digest:
        return name
    return f'{name.split("@", 1)[0]}@{digest}'
