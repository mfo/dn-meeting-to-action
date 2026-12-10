# meeting-bot

Un assistant de réunion qui tourne entièrement sur ce Mac : il enregistre la réunion, la transcrit
au fil de l'eau, relève en direct les décisions, les actions et les questions dans un tableau de
bord où vous les validez, puis rédige le compte rendu. Aucun son ni aucun texte ne quitte la
machine, sauf quand vous demandez la création d'une issue GitHub.

> **Prévenez les participants.** Enregistrer et transcrire une réunion suppose que tout le monde le
> sache. Dites-le en début de réunion, et ne lancez pas la capture si quelqu'un s'y oppose.

## Ce qu'il produit

Un dossier par réunion dans `~/meetings/<date>-<nom>/` :

- `transcript.md` : les tours de parole horodatés, attribués à « moi » (le micro) ou « les autres »
  (le son de la visio) ;
- `notes.md` : résumé, décisions, actions avec porteur, questions ouvertes ;
- `actions.md` : les actions seules, en cases à cocher, les vôtres en premier ;
- `transcript-live.md` : le transcript provisoire écrit pendant la réunion ;
- `entrees.md` : ce que l'assistant a relevé, rangé en validé, non relu et écarté ;
- `propositions/` : les brouillons d'issue ;
- `assistant/` : l'état du graphe de décision (voir plus bas).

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
meeting start "Point hebdo"   # démarre la capture, l'assistant et son tableau de bord
meeting start "Point hebdo" --no-assistant   # capture seule
meeting status                # une capture est-elle en cours ?
meeting live                  # sans assistant : la transcription au fil de l'eau dans le terminal
meeting stop                  # arrête, transcrit, rédige ; une notification signale la fin
meeting stop --keep-audio     # idem, en gardant l'audio
meeting notes ~/meetings/2026-12-10-point-hebdo       # refait le compte rendu d'une réunion transcrite
meeting dashboard ~/meetings/2026-12-10-point-hebdo   # rouvre le tableau de bord après la réunion
```

### Le tableau de bord

`meeting start` affiche son adresse, `http://127.0.0.1:8765/` par défaut. La page n'est servie
qu'à cette machine et ne charge rien d'extérieur.

- À gauche, le transcript qui défile. En haut, l'état du son des deux pistes et le retard de
  l'analyse sur la réunion.
- À droite, quatre listes qui se remplissent : décisions, actions, questions ouvertes, sujets de
  ticket. Chaque entrée montre le passage qui la fonde ; son horodatage ramène au transcript.
- Une entrée se corrige dans son champ, puis se valide ou s'écarte. Une entrée écartée n'est pas
  reproposée.
- Une action ou un sujet de ticket validé offre « Préparer une issue » : `pi` rédige un brouillon,
  que vous modifiez dans la page ou faites reprendre avec une consigne. « Créer l'issue » demande
  le dépôt et une confirmation.
- Les numéros de PR ou d'issue cités (« la PR 14762 ») sont retrouvés sur le dépôt
  `MEETING_GH_REPO`, s'il est défini.

Tout est sauvegardé à chaque pas : si l'assistant s'arrête, `meeting dashboard <dossier>` retrouve
les entrées, leurs validations et les brouillons. À `meeting stop`, l'assistant finit d'analyser
la fin de la réunion, puis le compte rendu part des entrées validées, complétées par le transcript
final. Le tableau de bord reste ouvert jusqu'à la réunion suivante.

`meeting start` vérifie que la sortie son du Mac passe par BlackHole et vous alerte sinon. Deux
minutes plus tard, une notification signale une piste des autres restée totalement silencieuse :
c'est le cas quand la visio envoie son audio vers un autre périphérique que la sortie du Mac.
`meeting status` refait les deux vérifications à la demande.

`meeting live` suit la capture en cours avec quelques secondes de retard, affiche chaque prise de
parole et l'écrit dans `transcript-live.md`. Ce transcript est provisoire : celui de `meeting stop`,
refait sur les pistes entières, reste la référence. Lancée en cours de réunion, la commande rattrape
d'abord le début.

Sans assistant (`--no-assistant`), et lancé dans un terminal, le compte rendu ne se fait pas en arrière-plan : `pi` reste ouvert après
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
| `MEETING_GH_REPO` | aucun : le dépôt des issues est demandé, les numéros cités ne sont pas cherchés |
| `MEETING_GRAPH_SETTING` | `base` |
| `MEETING_PORT` | `8765` |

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

## Le graphe de décision

L'assistant est un graphe [LangGraph](https://langchain-ai.github.io/langgraph/) : LangGraph
orchestre, `pi` exécute, Ollama est le seul fournisseur de modèle. Il y a deux graphes
(`src/meeting_bot/assistant/graphs.py`).

Le graphe de la réunion lit un morceau du transcript à la fois :

```mermaid
graph LR
  debut([morceau]) --> analyser --> retenir
  retenir -.->|numéro cité| chercher_references --> fin([fin])
  retenir -.-> fin
```

Chaque entrée retenue ouvre son propre fil dans le graphe d'une entrée, qui attend vos décisions :

```mermaid
graph LR
  debut([entrée]) --> attendre_decision
  attendre_decision -.->|écarter| ecarter --> fin([fin])
  attendre_decision -.->|valider| valider
  valider -.->|décision, question| fin
  valider -.->|action, ticket| attendre_demande
  attendre_demande -.->|préparer, reprendre| rediger --> attendre_demande
  attendre_demande -.->|modifier| enregistrer_brouillon --> attendre_demande
  attendre_demande -.->|créer| verifier_publication
  verifier_publication -.->|refus| attendre_demande
  verifier_publication -.->|accord| creer_issue --> fin
```

### Principes

- **Le modèle juge, le code route.** Seul `analyser` appelle le modèle, avec une sortie bornée par
  un schéma : type d'entrée, texte, numéro du tour, confiance, sujet de sécurité ou non. Toutes
  les arêtes sont du code. Ce qu'une entrée peut déclencher dépend du chemin qu'elle a suivi, pas
  d'une réponse du modèle.
- **Chaque appel au modèle est journalisé** (`journal.sqlite`) : entrée, sortie, modèle, version
  du prompt, durée. Un rejeu ressert les sorties enregistrées et suit exactement le même chemin.
- **L'état est sauvegardé à chaque pas** (`graph.sqlite`). Une entrée en attente survit à l'arrêt
  du programme, et un rejeu interrompu reprend au morceau suivant sans doublon.
- **Les effets de bord sont au bout du graphe, derrière une validation.** Un rejeu ne crée jamais
  d'issue et n'écrit que dans son propre dossier.
- **Le direct et le rejeu alimentent le même graphe** avec les mêmes morceaux.
- **Les prompts sont des fichiers versionnés** (`graph/prompts/`), désignés par un réglage
  (`graph/settings/<nom>.json` : prompt, modèle, réflexion, taille des morceaux, seuil de confiance).

### Branches et permissions

| Nœud | Ce qu'il fait | Ce qu'il peut toucher |
|---|---|---|
| `analyser` | Appelle le modèle sur un morceau, avec le glossaire, un résumé glissant et ce qui est déjà relevé | Ollama en local |
| `retenir` | Écarte ce qui est peu sûr ou déjà relevé, rattache chaque entrée à son tour de parole, repère les numéros cités | Rien |
| `chercher_references` | Demande à `gh` le titre et l'état d'une PR ou d'une issue | GitHub en lecture ; seul le numéro sort de la machine |
| `rediger` | Lance `pi` avec le skill `issue` et l'extension `confine-issue.ts` | Lire la demande, écrire le brouillon, rien d'autre |
| `verifier_publication` | Refuse en rejeu, sans dépôt, ou pour un sujet de sécurité vers un dépôt qui n'est pas privé | GitHub en lecture (visibilité du dépôt) |
| `creer_issue` | `gh issue create` | GitHub en écriture : le seul nœud qui publie |

`creer_issue` n'est atteignable qu'après une validation, un brouillon et une demande explicite.
Chaque branche rend aussi une phrase courte, `said`, pensée pour un futur agent qui répondrait à
voix haute.

### Rejouer et comparer

```sh
meeting replay ~/meetings/2026-12-10-point-hebdo                   # écrit replays/base/rapport.md
meeting replay ~/meetings/2026-12-10-point-hebdo --setting v3-large
meeting replay ~/meetings/2026-12-10-point-hebdo --dashboard --speed 60   # déroule le rejeu à l'écran
meeting compare ~/meetings/2026-12-10-point-hebdo base v3-large    # ce que chaque réglage relève
```

Un rejeu écrit dans `<réunion>/replays/<réglage>/` et ne modifie ni le transcript ni le compte
rendu. Son rapport liste les entrées avec leur passage, la durée d'analyse et le retard qu'elle
aurait eu en direct. `bench/graph-settings.md` garde les mesures qui ont conduit au réglage par
défaut.

### Pour un agent qui parlerait dans la réunion

Rien n'est implémenté. Il faudrait une synthèse vocale locale, un micro virtuel choisi comme entrée
dans la visio (un second périphérique de bouclage, pas BlackHole, déjà pris par l'écoute), une
règle de prise de parole (sur demande explicite, depuis votre micro seulement), et l'accord des
participants pour une voix de synthèse. Les phrases `said` des branches sont le texte à dire.

## Limites connues

- Sur un souffle ou un bruit de clavier, le modèle écrit parfois « Merci. » ou « Voilà. ». Une prise
  de parole est écartée quand elle est à la fois courte, nettement plus faible que la voix habituelle
  de la piste et réduite à un de ces mots. Les seuils (`transcribe.py`) n'ont pas été réglés sur un
  vrai enregistrement.
- Tous les autres participants partagent une piste : le transcript ne les distingue pas entre eux.
- Les deux pistes peuvent être décalées de quelques dixièmes de seconde l'une par rapport à l'autre.
- Si aucune parole n'est captée, l'audio est conservé pour diagnostic et aucun compte rendu n'est écrit.

## Ce qui n'a pas été vérifié

- **Le direct sur une vraie réunion.** L'assistant n'a tourné en direct que sur la réunion
  synthétique du test de bout en bout, qui dure moins de trois minutes. Le regroupement des
  morceaux quand l'analyse prend du retard n'a donc jamais été observé.
- **La pertinence.** Sur trois réunions réelles, le réglage par défaut retrouve les deux attendus
  connus d'une réunion ; le reste est à juger en lisant `replays/base/rapport.md`. Sur une réunion
  de 2 h 28 il relève 87 entrées, sans doute trop pour être relues en séance (voir
  `bench/graph-settings.md`).
- **La création réelle d'une issue.** `gh issue create` et le contrôle de visibilité du dépôt n'ont
  tourné que contre un double.
- **La recherche d'un numéro cité** n'a tourné que contre un double ; aucune des réunions rejouées
  n'avait de dépôt configuré.
- **La reprise du direct** après un arrêt de l'assistant en pleine réunion. La reprise est testée
  sur un rejeu ; en direct, l'assistant relancé relit la capture depuis le début et saute ce qui
  est déjà analysé, ce qui suppose que la transcription redonne les mêmes tours.
- **Le tableau de bord à l'écran** a été vérifié dans Chromium sur un rejeu (entrées, validation,
  brouillon rédigé par `pi`). L'état du son et la fenêtre de confirmation avant création ne l'ont
  pas été.
- **L'absence de télémétrie** est assurée par configuration (le traçage LangSmith est désactivé au
  chargement, un test le contrôle) ; le trafic réseau n'a pas été observé.

## Tests

```sh
uv run pytest                    # audio, transcript, graphe, rejeu, API du tableau de bord
uv run python tests/e2e/run.py   # bout en bout, plusieurs minutes, joue du son dans les périphériques
```

Le test de bout en bout fait dire une réunion de `tests/e2e/dialogue.txt` par les voix françaises de
macOS, la joue dans BlackHole (les autres) et dans le périphérique « Microsoft Teams Audio » (qui
remplace le micro, pour un test silencieux). Pendant la capture, il attend qu'une décision et une
action apparaissent dans le tableau de bord, valide l'action et fait rédiger son brouillon d'issue.
Il vérifie ensuite le transcript, le compte rendu et la suppression de l'audio. `gh` y est remplacé
par une commande qui échoue : rien ne part vers GitHub. Ne le lancez pas pendant une réunion. Sans Teams, indiquez un autre périphérique de bouclage avec `E2E_ME_DEVICE`.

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
