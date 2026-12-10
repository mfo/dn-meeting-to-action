# meeting-bot

Un assistant de réunion qui tourne entièrement sur ce Mac : il enregistre la réunion, la transcrit,
puis rédige le compte rendu et la liste des actions. Aucun son ni aucun texte ne quitte la machine.

> **Prévenez les participants.** Enregistrer et transcrire une réunion suppose que tout le monde le
> sache. Dites-le en début de réunion, et ne lancez pas la capture si quelqu'un s'y oppose.

## Ce qu'il produit

Un dossier par réunion dans `~/meetings/<date>-<nom>/` :

- `transcript.md` : les tours de parole horodatés, attribués à « moi » (le micro) ou « les autres »
  (le son de la visio) ;
- `notes.md` : résumé, décisions, actions avec porteur, questions ouvertes ;
- `actions.md` : les actions seules, en cases à cocher, les vôtres en premier.

L'audio est supprimé dès que le transcript est écrit.

## Prérequis

- macOS sur Apple Silicon, [`uv`](https://docs.astral.sh/uv/), `ffmpeg` ;
- [BlackHole 2ch](https://existential.audio/blackhole/) et un « Périphérique à sortie multiple »
  (Configuration audio et MIDI) qui envoie le son vers vos écouteurs **et** vers BlackHole ;
- [Ollama](https://ollama.com) avec le modèle `qwen4:35b-a3b`, et [pi](https://pi.dev) ;
- l'accès au micro autorisé pour votre terminal.

## Installation

```sh
uv sync
uv tool install --editable .   # installe la commande `meeting`
```

Le modèle de transcription (Cohere Transcribe 2.0, environ 4 Go) est téléchargé depuis Hugging Face
à la première transcription. C'est le seul accès réseau ; ensuite tout fonctionne hors ligne.

## Usage

Avant la réunion, choisissez le « Périphérique à sortie multiple » comme sortie son du Mac, et
portez des écouteurs : sur haut-parleurs, votre micro capte aussi les autres participants.

```sh
meeting start "Point hebdo"   # démarre la capture
meeting status                # une capture est-elle en cours ?
meeting live                  # dans un second terminal : la transcription au fil de l'eau
meeting stop                  # arrête, transcrit, rédige ; une notification signale la fin
meeting stop --keep-audio     # idem, en gardant l'audio
meeting notes ~/meetings/2026-12-10-point-hebdo   # refait le compte rendu d'une réunion transcrite
```

`meeting start` vérifie que la sortie son du Mac passe par BlackHole et vous alerte sinon. Deux
minutes plus tard, une notification signale une piste des autres restée totalement silencieuse :
c'est le cas quand la visio envoie son audio vers un autre périphérique que la sortie du Mac.
`meeting status` refait les deux vérifications à la demande.

`meeting live` suit la capture en cours avec quelques secondes de retard, affiche chaque prise de
parole et l'écrit dans `transcript-live.md`. Ce transcript est provisoire : celui de `meeting stop`,
refait sur les pistes entières, reste la référence. Lancée en cours de réunion, la commande rattrape
d'abord le début.

Lancé dans un terminal, le compte rendu ne se fait pas en arrière-plan : `pi` reste ouvert après
avoir écrit les deux fichiers et propose des suites (issue GitHub, message de suivi, questions à
poser). Choisissez-en une : il écrit un brouillon dans `propositions/`, que vous corrigez avec lui.
Une issue n'est créée qu'à votre demande, par `gh issue create`, après une fenêtre de confirmation
qui montre la commande. C'est le seul moment où du texte quitte la machine. Quittez `pi` avec
Ctrl+D. Hors terminal (script, test), seuls les deux fichiers sont écrits.

Le fichier `~/meetings/glossaire.md`, s'il existe, est lu avant chaque compte rendu : une ligne par
terme de l'équipe, suivie de ses déformations connues (`- GraphQL — « Rafael », « graph QL »`). Le
compte rendu et les brouillons écrivent alors le terme juste ; le transcript, lui, n'est pas corrigé.

Réglages par variables d'environnement, avec leurs valeurs par défaut :

| Variable | Défaut |
|---|---|
| `MEETING_HOME` | `~/meetings` |
| `MEETING_OTHERS_DEVICE` | `BlackHole 2ch` |
| `MEETING_ME_DEVICE` | `Micro MacBook Pro` |
| `MEETING_OUTPUT_DEVICES` | `Périphérique à sortie multiple,Multi-Output Device,BlackHole 2ch` |
| `MEETING_ASR_MODEL` | `mlx-community/cohere-transcribe-2.0-bf16` |
| `MEETING_LLM_MODEL` | `qwen4:35b-a3b` |
| `MEETING_GH_REPO` | aucun : le dépôt des issues est demandé |

Les noms de périphériques sont ceux de `ffmpeg -f avfoundation -list_devices true -i ""`.

## Comment ça marche

1. `ffmpeg` enregistre les deux périphériques en segments wav de 5 s, une piste par côté.
2. Chaque piste est découpée sur ses silences, et chaque prise de parole est transcrite par
   [mlx-audio](https://github.com/Blaizzy/mlx-audio). Les deux pistes sont ensuite fusionnées par
   ordre chronologique.
3. `pi` pilote le modèle Ollama avec le skill `pi/skills/compte-rendu`. L'extension
   `pi/extensions/confine.ts` limite l'agent à lire le dossier de la réunion, à écrire `notes.md`,
   `actions.md` et les brouillons de `propositions/`, et à lancer `gh issue create` après confirmation. La commande vérifie d'abord que le transcript tient dans le contexte servi par
   Ollama, qui tronque sans prévenir.

## Limites connues

- Sur un souffle ou un bruit de clavier, le modèle écrit parfois « Merci. » ou « Voilà. ». Une prise
  de parole est écartée quand elle est à la fois courte, nettement plus faible que la voix habituelle
  de la piste et réduite à un de ces mots. Les seuils (`transcribe.py`) n'ont pas été réglés sur un
  vrai enregistrement.
- Tous les autres participants partagent une piste : le transcript ne les distingue pas entre eux.
- Les deux pistes peuvent être décalées de quelques dixièmes de seconde l'une par rapport à l'autre.
- Si aucune parole n'est captée, l'audio est conservé pour diagnostic et aucun compte rendu n'est écrit.

## Tests

```sh
uv run pytest                    # découpage sur les silences et fusion des pistes
uv run python tests/e2e/run.py   # bout en bout, environ trois minutes
```

Le test de bout en bout fait dire une réunion de `tests/e2e/dialogue.txt` par les voix françaises de
macOS, la joue dans BlackHole (les autres) et dans le périphérique « Microsoft Teams Audio » (qui
remplace le micro, pour un test silencieux), puis vérifie le transcript, le compte rendu et la
suppression de l'audio. Sans Teams, indiquez un autre périphérique de bouclage avec `E2E_ME_DEVICE`.

## Comparer un modèle de transcription

```sh
uv run --group bench python bench/fetch_fleurs.py     # 80 phrases françaises avec leur référence
uv run --group bench python bench/bench.py mlx-community/parakeet-tdt-0.6b-v3 parakeet-v3
uv run --group bench python bench/score.py
```

Mesures du 10 décembre 2026 sur un M5 Max (FLEURS fr, 13 min d'audio, phrases lues) :

| Modèle | Taux d'erreur | Vitesse |
|---|---|---|
| Cohere Transcribe 2.0 | 2,30 % | 86× le temps réel |
| Qwen3-ASR 1.7B | 3,79 % | 27× |
| Cohere Transcribe 2.0 nano | 4,25 % | 170× |
| Parakeet v3 | 4,45 % | 216× |
| whisper large-v3-turbo (whisper.cpp) | 5,12 % | 50× |

Ce sont des phrases lues par un seul locuteur : à refaire sur un vrai enregistrement de réunion.
