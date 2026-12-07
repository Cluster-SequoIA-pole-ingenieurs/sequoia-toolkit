# Pilotage de Pi en mode RPC

Scaffolding de l'équipe ingénierie : un client **asynchrone en Python standard**
pour piloter [`pi --mode rpc`](../../docs/rpc.md) en sous-processus, via
stdin/stdout en JSONL.

Ce code est volontairement placé dans `tools/`, **hors du wheel** `sequoia-toolkit`
distribué aux chercheuses et chercheurs : il s'agit d'un utilitaire interne
d'équipe, pas d'une fonctionnalité HPC/IA d'un projet de recherche.

## Pourquoi ce fichier

- Lancer Pi en tant que *long-lived subprocess* contrôlé par un script Python
  (lancement en lot, orchestration, retry, file d'attente de prompts…).
- Réutiliser le même socle d'un projet ingénierie à l'autre, sans le réécrire.

## Usage minimal

Le binaire `pi` doit être présent dans le `PATH`.

```python
import asyncio

from pi_rpc import PiRpcClient


async def main() -> None:
    async with PiRpcClient(cwd=".") as client:
        result = await client.prompt_and_wait("Résume ce dépôt en une phrase.")
        print(result.assistant_text, flush=True)


asyncio.run(main())
```

Exécution :

```bash
cd tools/pi_rpc
PYTHONPATH=. python -m demo
```

## Ce que fait le client

| Méthode | Rôle |
|---|---|
| `prompt_and_wait(msg, timeout=300, images=...)` | envoie un prompt et attend `agent_settled` ; retourne un `TurnResult` |
| `steer(msg)` / `abort()` | redirect / interrompt le tour en cours |
| `bash(cmd)` | exécute une commande shell via Pi (sorties via `bash_execution_update`) |
| `send_command(type, ...)` | commande RPC générique, corrélée par `id` |
| `get_state()` / `get_session_stats()` | état / stats de la session |

`TurnResult` expose `assistant_text`, `tool_calls`, `events`, `settled` et
`aborted`.

## Points de conception (validés contre le protocole)

- **Framing strict** : lecture binaire découpée sur `\n` (CRLF toléré), comme
  l'exige le protocole ; pas de *line reader* Unicode qui casserait sur
  `U+2028/2029`.
- **`agent_settled`** et non `agent_end` : marque la fin réelle du tour après
  retries, compaction et follow-ups.
- **Corrélation par `id`** (uuid) plutôt que par ordre de réponse.
- **`disposition == "handled"`** court-circuitté : si une extension consomme le
  prompt, aucun `agent_settled` n'arrive.
- **Extension UI** : les *dialog methods* (`select/confirm/input/editor`) sont
  annulées proprement en mode headless ; les *fire-and-forget* ignorées.
- **stderr** drainé mais jamais parsé comme protocole.
- **Pas de binaire `pi` pipé** : pip install ne sert à rien ici, le client
  dépend juste du binaire dans le `PATH`.

## À faire

- [ ] Support complet de `bash_execution_update` (corrélation des sorties
      incrémentales à l'`id` de la commande `bash`).
- [ ] Gestion d'un callback événements `async` (actuellement synchrone, appelé
      dans la tâche de lecture).
- [ ] Tests pytest si le compilateur `pi` est disponible en CI.
