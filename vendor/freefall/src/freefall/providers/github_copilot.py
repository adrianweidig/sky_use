"""Opt-in GitHub Copilot planner via the official local SDK and an owned stdio runtime.

One disposable, empty-mode session per turn. The runtime alone may consult the
user's existing GitHub CLI login. No browser auth, token import, BYOK or Codex
fallback. No Copilot tool is needed to return Freefall command lines.
"""

from __future__ import annotations

import asyncio
import os
import re
from importlib import metadata, util
from pathlib import Path
from tempfile import TemporaryDirectory

from .base import ProviderError, StreamTiming
from .chatgpt import MAX_LINE_CHARS, MAX_LINES_PER_CALL, ownership_issue, trusted_executable

SDK_VERSION = "2.0.16"
TURN_TIMEOUT = 90
_DISABLED = {"disabled", "not_configured"}
_REFUSED = "GitHub Copilot could not confirm a tool-free turn with the selected model."
_SETUP = f"Install microsoft-copilot-sdk=={SDK_VERSION} separately in the planner environment."
_ACCESS = "Check your existing GitHub CLI sign-in and Copilot model access outside SkyUse."


def _sdk():
    # Version 2 uses the grouped, protocol-4 empty-mode contract. Never attempt
    # a legacy session or the SDK's default automatic runtime download.
    try:
        distribution = metadata.distribution("microsoft-copilot-sdk")
        spec = util.find_spec("copilot")
        if (
            distribution.version != SDK_VERSION
            or not spec
            or not spec.origin
            or Path(spec.origin).resolve() != distribution.locate_file("copilot/__init__.py").resolve()
        ):
            raise ProviderError(_SETUP)
        from copilot import AgentMessageSource, CopilotClient, RuntimeConnection
        from copilot.rpc import PermissionDecisionReject
    except ImportError:
        raise ProviderError(_SETUP) from None
    return CopilotClient, RuntimeConnection, PermissionDecisionReject, AgentMessageSource


def _executable(variable: str, names: set[str]) -> str:
    path = os.environ.get(variable, "")
    if path and Path(path).name in names and os.pathsep not in path:
        trusted = trusted_executable(path)
        if trusted:
            return trusted
    raise ProviderError(f"Set {variable} explicitly to an absolute, trusted executable path.")


def _environment(gh: str) -> dict[str, str]:
    # The SDK sets COPILOT_HOME to the temporary base directory. The dedicated
    # PATH permits its documented gh login lookup without inheriting PATH.
    return {
        "HOME": str(Path.home()),
        "PATH": str(Path(gh).parent),
        "GH_HOST": "github.com",
        "GH_PROMPT_DISABLED": "1",
        "GH_NO_UPDATE_NOTIFIER": "1",
        "COPILOT_TELEMETRY_DISABLED": "true",
        "COPILOT_SKIP_CLI_DOWNLOAD": "1",
    }


def _model_id(model: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}", model) or model.lower() in {"auto", "fusion"}:
        raise ProviderError("Choose one explicit vision model ID with github-copilot:<model>.")
    return model


def _check_model(models, selected: str) -> str | None:
    matching = [m for m in models if m.id == selected]
    if len(matching) != 1:
        raise ProviderError("The chosen GitHub Copilot model is unavailable or ambiguous. " + _ACCESS)
    model = matching[0]
    if model.policy is not None and model.policy.state.value != "enabled":
        raise ProviderError("The selected Copilot model is disabled or requires a policy decision.")
    if model.capabilities.supports.vision is not True:
        raise ProviderError("The selected GitHub Copilot model has no confirmed image support.")
    if model.provider is not None:
        if model.provider.kind.value != "copilot":
            raise ProviderError("Only models offered through GitHub Copilot can be selected here.")
        return model.provider.id
    return None


class _Guard:
    """Reject tool approvals and discard every result from a contaminated turn."""

    def __init__(self, model: str, provider_id: str | None, reject):
        self.model = model
        self.provider_id = provider_id
        self.reject = reject
        self.blocked = False

    def permission(self, *_):
        self.blocked = True
        return self.reject()

    def before_tool(self, *_):
        self.blocked = True
        return {"permissionDecision": "deny"}

    def event(self, event):
        try:
            kind, data = event.type.value, event.data
            if kind.startswith(("tool.", "subagent.", "mcp.")) or kind in {"permission.requested", "session.error"}:
                self.blocked = True
            elif kind == "session.model_change":
                self._model(data.new_model, data.provider_id)
            elif kind == "session.mcp_servers_loaded":
                self._servers(data.servers)
            elif kind == "session.mcp_server_status_changed":
                self._servers([data])
            elif kind == "session.mcp_server_tools_loaded" and data.tool_count:
                self.blocked = True
            elif kind == "assistant.message":
                if data.tool_requests or data.server_tools:
                    self.blocked = True
                self._model(data.model or self.model, data.provider_id)
        except Exception:
            self.blocked = True

    def _model(self, model, provider_id):
        if model != self.model or provider_id not in (None, self.provider_id):
            self.blocked = True

    def _servers(self, servers):
        if any(s.status.value not in _DISABLED for s in servers):
            self.blocked = True

    async def verify(self, session):
        current = await session.rpc.model.get_current()
        self._model(current.model_id, current.provider_id)
        self._servers((await session.rpc.mcp.list()).servers)
        # A fresh runtime can report null until it initializes tools. The
        # empty allowlist, source exclusions and denial hooks apply from create.
        tools = (await session.rpc.tools.get_current_metadata()).tools
        if self.blocked or tools not in (None, []):
            raise ProviderError(_REFUSED)


class CopilotProvider:
    supports_images = True
    supports_audio_in = False
    coordinate_space = "pixels"

    def __init__(self, model: str):
        self.model = _model_id(model)
        self.name = f"github-copilot:{self.model}"

    async def _turn(self, client, reject, source, work, messages, images):
        await client.start()
        auth = await client.get_auth_status()
        if auth.is_authenticated is not True or auth.host not in (None, "github.com", "https://github.com"):
            raise ProviderError("No compatible GitHub Copilot login. " + _ACCESS)
        provider_id = _check_model(await client.list_models(), self.model)
        guard = _Guard(self.model, provider_id, reject)
        session = await client.create_session(
            model=self.model,
            working_directory=work,
            enable_config_discovery=False,
            tools={"available_tools": [], "excluded_tools": ["builtin:*", "mcp:*", "custom:*"]},
            permissions={"on_request": guard.permission},
            hooks={
                "handlers": {"on_pre_tool_use": guard.before_tool},
                "enable_repository_hooks": False,
                "enable_host_hooks": False,
            },
            events={"on_event": guard.event},
            mcp={"servers": {}, "disabled_servers": ["github-mcp-server", "githubiq"]},
            github={"telemetry_enabled": False, "interactive_user": False},
            agents={"included_builtin_agents": [], "definitions": []},
            skills={"enabled": False},
            system_message={"mode": "append", "content": "Return only the requested Freefall command lines as text."},
        )
        await guard.verify(session)
        self.timing.mark_headers()
        # Task and frames are withheld until authentication, model, tools and
        # MCP have been checked. Use inline blobs only, never user file paths.
        response = await session.send_and_wait(
            "\n\n".join(f"[{m.role}]\n{m.content}" for m in messages if m.content),
            source=source("skyuse"),
            attachments=[{"type": "blob", "mimeType": "image/jpeg", "data": frame.b64()} for frame in images],
            max_tool_turns=1,
            timeout=TURN_TIMEOUT,
        )
        if not response or response.type.value != "assistant.message":
            raise ProviderError("GitHub Copilot returned no final answer.")
        guard.event(response)
        await guard.verify(session)
        text = response.data.content
        if not isinstance(text, str) or not text.strip() or "\0" in text:
            raise ProviderError("GitHub Copilot returned no usable text.")
        lines = text.splitlines()
        if len(lines) > MAX_LINES_PER_CALL or any(len(line) > MAX_LINE_CHARS for line in lines):
            raise ProviderError("GitHub Copilot exceeded the command limits.")
        return text

    async def stream(self, messages, *, images=(), tools=(), max_tokens=800):
        self.timing = StreamTiming()
        if tools:
            raise ProviderError("GitHub Copilot tools are disabled for planning.")
        if ownership_issue():
            raise ProviderError("GitHub Copilot planning requires POSIX executable ownership checks.")
        binary = _executable("FREEFALL_COPILOT_BIN", {"copilot", "copilot-runtime"})
        gh = _executable("FREEFALL_GH_BIN", {"gh"})
        try:
            client_cls, runtime_cls, reject, source = _sdk()
            with TemporaryDirectory(prefix="skyuse-copilot-") as root:
                work, state = Path(root) / "work", Path(root) / "state"
                work.mkdir(mode=0o700)
                state.mkdir(mode=0o700)
                runtime = runtime_cls.for_spawned_stdio(
                    path=binary, working_directory=str(work), base_directory=str(state), env=_environment(gh)
                )
                client = client_cls(mode="empty", runtime=runtime, github={"use_logged_in_user": True})
                try:
                    async with asyncio.timeout(TURN_TIMEOUT):
                        text = await self._turn(client, reject, source, str(work), messages, images)
                finally:
                    try:
                        async with asyncio.timeout(4):
                            await client.stop()
                    except Exception:
                        await client.force_stop()
        except ProviderError:
            raise
        except TimeoutError:
            raise ProviderError("The GitHub Copilot planner timed out.") from None
        except Exception:
            # SDK exception text can include account details, paths or prompts.
            raise ProviderError(
                "GitHub Copilot planning failed. Check the installed SDK and runtime. " + _ACCESS
            ) from None
        # Only the final answer is released, once, after the session is closed.
        self.timing.mark_token()
        self.timing.mark_done()
        yield text


def create(model: str, config) -> CopilotProvider:
    return CopilotProvider(model)
