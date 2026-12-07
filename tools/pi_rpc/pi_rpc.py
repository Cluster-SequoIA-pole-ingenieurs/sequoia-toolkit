"""Client asynchrone pour piloter ``pi --mode rpc`` via stdin/stdout JSONL.

Scaffolding de l'equipe ingenierie : permet a un script Python de demarrer Pi
en sous-processus, de lui envoyer un prompt, puis d'attendre la fin complete du
tour (``agent_settled``) en suivant les evenements au fil de l'eau.

Usage minimal::

    import asyncio

    from pi_rpc import PiRpcClient

    async def main() -> None:
        async with PiRpcClient(cwd=".") as client:
            result = await client.prompt_and_wait("Resume ce depot.")
            print(result.assistant_text, flush=True)

    asyncio.run(main())

Protocole de reference : ``docs/rpc.md``, ``docs/rpc-commands.md`` et
``docs/json.md`` de Pi. Ce module n'a pas d'autre dependance que la
bibliotheque standard ; il invoque le binaire ``pi`` present dans le ``PATH``.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

# Evenements deja visibles dans une sortie JSON : taille max des buffers de
# sous-processus (gros diffs, sorties d'outils, etc.).
_STREAM_LIMIT = 10 * 1024 * 1024  # 10 Mo


class PiRpcError(Exception):
    """Levee lorsqu'une commande RPC Pi echoue ou expire."""


@dataclass
class TurnResult:
    """Resultat agrege d'un tour complet d'execution de l'agent."""

    assistant_text: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    settled: bool = False
    aborted: bool = False


class PiRpcClient:
    """Client asynchrone pour piloter ``pi --mode rpc`` via stdin/stdout JSONL.

    Le client doit etre construit et utilise dans le meme ``asyncio`` run loop
    (il gere un sous-processus, des taches et des ``asyncio.Queue``). Utiliser
    le gestionnaire de contexte ou ``start()`` / ``stop()``.
    """

    def __init__(  # noqa: PLR0913, PLR0917 -- parametres volontaires et explicites
        self,
        cwd: str = ".",
        provider: str | None = None,
        model: str | None = None,
        no_session: bool = True,
        extra_args: list[str] | None = None,
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.cwd = cwd
        self.provider = provider
        self.model = model
        self.no_session = no_session
        self.extra_args = extra_args or []
        # Note : on_event est appele de maniere synchrone dans la tache de
        # lecture ; un callback lent retarde la resolution des reponses.
        self.on_event = on_event

        self._proc: asyncio.subprocess.Process | None = None
        self._reader_task: asyncio.Task[None] | None = None
        self._stderr_task: asyncio.Task[None] | None = None
        self._pending: dict[str, asyncio.Future[Any]] = {}
        # Le queue n'est cree qu'au demarrage, une fois le loop fixe.
        self._event_queue: asyncio.Queue[dict[str, Any]] | None = None

    # ------------------------------------------------------------------ cycle de vie

    async def start(self) -> None:
        """Demarre le sous-processus ``pi --mode rpc``."""
        cmd = ["pi", "--mode", "rpc"]
        if self.no_session:
            cmd.append("--no-session")
        if self.provider:
            cmd.extend(["--provider", self.provider])
        if self.model:
            cmd.extend(["--model", self.model])
        cmd.extend(self.extra_args)

        try:
            self._proc = await asyncio.create_subprocess_exec(
                *cmd,
                cwd=self.cwd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                limit=_STREAM_LIMIT,
            )
        except FileNotFoundError as exc:  # binaire `pi` absent du PATH
            raise PiRpcError("Le binaire 'pi' est introuvable dans le PATH.") from exc

        self._event_queue = asyncio.Queue()
        self._reader_task = asyncio.create_task(self._read_stdout())
        self._stderr_task = asyncio.create_task(self._read_stderr())

    async def stop(self) -> None:
        """Arrete proprement le processus Pi (EOF stdin puis SIGTERM si besoin)."""
        if self._proc and self._proc.returncode is None:
            if self._proc.stdin:
                self._proc.stdin.close()  # shutdown ordonne
            try:
                await asyncio.wait_for(self._proc.wait(), timeout=5.0)
            except asyncio.TimeoutError:
                self._proc.terminate()  # SIGTERM = shutdown ordonne aussi
                try:
                    await asyncio.wait_for(self._proc.wait(), timeout=5.0)
                except asyncio.TimeoutError:
                    self._proc.kill()
                    await self._proc.wait()

        for task in (self._reader_task, self._stderr_task):
            if task and not task.done():
                task.cancel()

    async def __aenter__(self) -> PiRpcClient:
        await self.start()
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        await self.stop()

    # ------------------------------------------------------------------ lecture

    async def _read_stdout(self) -> None:
        """Lit stdout strictement decoupe sur LF (exigence du protocole RPC Pi)."""
        proc = self._proc
        stdout = proc.stdout if proc else None
        if stdout is None:
            raise PiRpcError("Le flux stdout de Pi est indisponible (processus arrete).")
        buffer = bytearray()

        while True:
            chunk = await stdout.read(65536)
            if not chunk:
                break
            buffer.extend(chunk)

            while True:
                newline_idx = buffer.find(b"\n")
                if newline_idx == -1:
                    break
                raw_line = bytes(buffer[:newline_idx])
                del buffer[: newline_idx + 1]

                if raw_line.endswith(b"\r"):  # autorise le CRLF
                    raw_line = raw_line[:-1]
                if not raw_line:
                    continue

                try:
                    msg = json.loads(raw_line.decode("utf-8"))
                except json.JSONDecodeError as exc:
                    raise PiRpcError(f"Ligne JSONL invalide recue de Pi : {exc}") from exc

                await self._dispatch_message(msg)

    async def _read_stderr(self) -> None:
        """Draine stderr pour eviter tout blocage du buffer OS du sous-processus.

        stderr ne doit jamais etre parse comme protocole : il transporte des
        diagnostics et logs d'application.
        """
        proc = self._proc
        stderr = proc.stderr if proc else None
        if stderr is None:
            return
        while True:
            line = await stderr.readline()
            if not line:
                break

    async def _dispatch_message(self, msg: dict[str, Any]) -> None:
        msg_type = msg.get("type")

        # Reponse a une commande RPC, correlee par `id`.
        if msg_type == "response":
            req_id = msg.get("id")
            if not isinstance(req_id, str) or req_id not in self._pending:
                return
            fut = self._pending.pop(req_id)
            if not fut.done():
                fut.set_result(msg)
            return

        # Requete UI d'une extension (mode headless : annule proprement les
        # dialog methods, ignore les fire-and-forget comme notify/setStatus).
        if msg_type == "extension_ui_request":
            req_id = msg.get("id")
            method = msg.get("method")
            if req_id and method in {"select", "confirm", "input", "editor"}:
                await self._send_raw(
                    {"type": "extension_ui_response", "id": req_id, "cancelled": True}
                )
            return

        # Tout le reste : evenements de cycle de vie de l'agent.
        if self.on_event:
            self.on_event(msg)
        if self._event_queue is not None:
            self._event_queue.put_nowait(msg)

    # ------------------------------------------------------------------ ecriture

    def _require_running(self) -> None:
        """Verifie que le processus Pi est demarre et toujours vivant."""
        if self._proc is None or self._proc.returncode is not None:
            raise PiRpcError("Le processus Pi n'est pas demarre ou est arrete.")

    async def _send_raw(self, payload: dict[str, Any]) -> None:
        self._require_running()
        proc = self._proc
        stdin = proc.stdin if proc else None
        if stdin is None:
            raise PiRpcError("Le flux stdin de Pi est indisponible.")
        line = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        stdin.write(line)
        await stdin.drain()

    # ------------------------------------------------------------------ commandes

    async def send_command(
        self,
        cmd_type: str,
        timeout: float = 30.0,
        **params: Any,
    ) -> dict[str, Any]:
        """Envoie une commande RPC et attend sa ``response`` associee."""
        self._require_running()
        req_id = str(uuid.uuid4())
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[Any] = loop.create_future()
        self._pending[req_id] = fut

        await self._send_raw({"id": req_id, "type": cmd_type, **params})

        try:
            resp = await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError as exc:
            self._pending.pop(req_id, None)
            raise PiRpcError(f"Timeout sur la commande '{cmd_type}' apres {timeout}s") from exc

        if not resp.get("success", False):
            raise PiRpcError(f"Echec '{cmd_type}' : {resp.get('error')}")
        return resp.get("data") or {}

    async def prompt_and_wait(
        self,
        message: str,
        timeout: float = 300.0,
        images: list[dict[str, Any]] | None = None,
    ) -> TurnResult:
        """Envoie un prompt et attend la fin complete du tour (``agent_settled``).

        Les images suivent le format ``ImageContent`` de Pi :
        ``{"type": "image", "data": "<base64>", "mimeType": "image/png"}``.
        """
        # Vide les evenements residuels a eventuels avant de lancer le tour.
        queue = self._event_queue
        if queue is None:
            raise PiRpcError("Client non demarre : appeler start() d'abord.")
        while not queue.empty():
            queue.get_nowait()

        params: dict[str, Any] = {"message": message}
        if images:
            params["images"] = images

        resp = await self.send_command("prompt", timeout=30.0, **params)
        result = TurnResult()

        # `disposition == "handled"` : un extension/input handler a consomme le
        # prompt, aucun tour ne demarre => aucun agent_settled a attendre.
        if resp.get("disposition") == "handled":
            result.settled = True
            return result

        deadline = asyncio.get_running_loop().time() + timeout
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                await self._safe_abort()
                raise PiRpcError(f"Timeout d'execution du tour apres {timeout}s")

            event = await asyncio.wait_for(queue.get(), timeout=remaining)
            result.events.append(event)
            etype = event.get("type")

            # Streaming du texte de l'assistant.
            if etype == "message_update":
                delta_event = event.get("assistantMessageEvent", {})
                if delta_event.get("type") == "text_delta":
                    result.assistant_text += delta_event.get("delta", "")

            # Appels d'outils.
            elif etype == "tool_execution_start":
                result.tool_calls.append(
                    {
                        "toolCallId": event.get("toolCallId"),
                        "toolName": event.get("toolName"),
                        "args": event.get("args"),
                    }
                )

            # La fin des hooks post-tour (retries, compaction, follow-ups).
            elif etype == "agent_settled":
                result.settled = True
                result.aborted = bool(event.get("aborted", False))
                break

        return result

    async def steer(self, message: str) -> None:
        """Injection d'une instruction de redirection en cours d'execution."""
        await self.send_command("steer", message=message)

    async def abort(self) -> None:
        """Interrompt immediatement le tour en cours."""
        await self.send_command("abort")

    async def _safe_abort(self) -> None:
        """Annulation best-effort en cas de timeout (ne doit pas cacher l'erreur)."""
        with contextlib.suppress(PiRpcError):
            await self.abort()

    async def bash(self, command: str) -> dict[str, Any]:
        """Execute une commande shell via Pi (session active).

        Les sorties incrementales arrivent par les evenements
        ``bash_execution_update`` (qui repete l'``id`` de cette commande) ;
        le resultat renvoye ici est la ``response`` immediate de la commande.
        """
        return await self.send_command("bash", command=command)

    async def get_state(self) -> dict[str, Any]:
        """Etat courant (modele actif, statut streaming, etc.)."""
        return await self.send_command("get_state")

    async def get_session_stats(self) -> dict[str, Any]:
        """Statistiques de tokens et de cout de la session."""
        return await self.send_command("get_session_stats")
