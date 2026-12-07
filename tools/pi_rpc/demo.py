"""Mini-demonstration du client Pi RPC.

Usage (depuis tools/pi_rpc) ::

    PYTHONPATH=. python -m demo [message]

Exige le binaire ``pi`` dans le PATH.
"""

from __future__ import annotations

import asyncio
import sys

from pi_rpc import PiRpcClient


async def main(prompt: str) -> None:
    async with PiRpcClient(cwd=".") as client:
        result = await client.prompt_and_wait(prompt)

        print(result.assistant_text, flush=True)
        for call in result.tool_calls:
            print(f"[outil : {call['toolName']}]", file=sys.stderr, flush=True)
        print(f"(settled={result.settled}, aborted={result.aborted})", file=sys.stderr)


if __name__ == "__main__":
    message = " ".join(sys.argv[1:]) or "Resume ce depot en une phrase."
    asyncio.run(main(message))
