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
- `propositions/` : les brouillons d'issue ; `captures/` : les captures d'écran jointes à une entrée ;
- `assistant/` : l'état du graphe de décision (voir plus bas).

L'audio reste dans `audio/`, une piste par côté : rien ne le supprime, c'est à vous de le faire
quand vous n'en avez plus besoin.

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
meeting transcribe ~/meetings/2026-12-10-point-hebdo  # finit une réunion dont l'arrêt a échoué (audio encore là)
meeting import enregistrement.m4a "Entraînement"       # fabrique une réunion à partir d'un fichier audio
meeting notes ~/meetings/2026-12-10-point-hebdo       # refait le compte rendu d'une réunion transcrite
meeting dashboard ~/meetings/2026-12-10-point-hebdo   # rouvre le tableau de bord après la réunion
```

### Le tableau de bord

`meeting start` affiche son adresse, `http://127.0.0.1:8765/` par défaut. La page n'est servie
qu'à cette machine et ne charge rien d'extérieur. Deux captures sont dans `docs/captures/`.

- **Le fil de la réunion**, en haut : un chapitre par sujet abordé, dont la largeur suit la durée,
  et un repère par chose relevée. Cliquer un chapitre ou un repère y amène.
- **En ce moment**, à gauche : les quatre dernières phrases, et un bouton pour en afficher plus.
  Chaque phrase se corrige ; la correction propose une ligne pour le glossaire.
- **Le chapitre**, à droite : ses entrées (décisions, actions, questions, sujets de ticket), chacune
  avec les phrases exactes qui la fondent. Les questions restées en suspens sont rappelées en tête,
  quel que soit le chapitre où elles ont été posées.

Une entrée vit pendant son chapitre : la suite de la discussion la précise, ferme une question qui
reçoit sa réponse, fusionne deux redites, retire ce que le groupe abandonne. Rien ne demande de
réponse immédiate. Quand vous prenez une entrée (corriger, valider, écarter), l'analyse ne la
réécrit plus : elle propose une mise à jour, que vous acceptez ou non.

Sur une entrée, « Enrichir » permet d'ajouter une note, le lien copié dans le presse-papiers ou
une capture d'écran, et montre l'historique de ses versions. Pour lui rattacher une phrase,
sélectionnez l'entrée par son numéro puis cliquez « Rattacher » sur la phrase. Un chapitre se
renomme, se coupe (« Nouveau sujet ») et se fusionne avec le précédent.

Une action ou un sujet de ticket validé offre « Préparer une issue » : `pi` rédige un brouillon,
qui suit ensuite son entrée et se reprend quand elle s'enrichit, jusqu'à ce que vous
l'enregistriez vous-même. « Créer l'issue » envoie exactement le texte affiché, après une
confirmation. Si `pi` ou `gh` échoue, la raison s'affiche sur l'entrée et vous pouvez réessayer.

### À la voix

Dites le mot d'appel puis un ordre, sur votre micro : « OK ordinateur, valide l'entrée un ». Vous
pouvez vous couper dans la visio pour le dire : l'outil écoute le micro lui-même. Le mot d'appel
se règle avec `MEETING_WAKE_WORD`. Les ordres compris : valider ou écarter une entrée, la
compléter avec ce qui vient d'être dit, préparer son issue, ouvrir un nouveau sujet, lui joindre
le lien du presse-papiers ou une capture d'écran. La page affiche l'ordre entendu et ce qui a été
fait. Créer une issue ne se fait pas à la voix. Le même ordre peut se taper dans « Donner un
ordre ».

L'ordre est reconnu dans le transcript : comptez une dizaine de secondes entre la phrase et son
effet. Seule votre piste donne des ordres ; sans casque, votre micro capte aussi les autres.

Tout est sauvegardé à chaque pas : si l'assistant s'arrête, `meeting dashboard <dossier>` retrouve
les entrées, leurs validations et les brouillons. À `meeting stop`, l'assistant finit d'analyser
la fin de la réunion, puis le compte rendu part des entrées validées, complétées par le transcript
final. Le tableau de bord reste ouvert jusqu'à la réunion suivante.

`meeting start` vérifie que la sortie son du Mac passe par BlackHole. Ensuite, toutes les trente
secondes, la capture est contrôlée : enregistrement toujours en cours, son des autres participants
reçu dans les deux dernières minutes, sortie son inchangée. Chaque problème est notifié une fois
et affiché en rouge dans le tableau de bord ; `meeting status` les liste à la demande. Si une
piste n'a rien reçu pendant tout ou partie de la réunion, le transcript et le compte rendu le
disent en tête.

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
| `MEETING_WAKE_WORD` | `OK ordinateur` |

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

Le graphe de la réunion reçoit soit un morceau du transcript, soit un ordre dicté :

```mermaid
graph LR
  debut([morceau ou ordre]) -.->|morceau| analyser --> appliquer
  appliquer -.->|numéro cité| chercher_references --> fin([fin])
  appliquer -.-> fin
  debut -.->|ordre| interpreter --> fin
```

Chaque entrée créée ouvre son propre fil dans le graphe d'une entrée, qui attend vos décisions :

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
  verifier_publication -.->|accord| creer_issue
  creer_issue -.->|échec| attendre_demande
  creer_issue -.->|créée| fin
```

### Ce qu'est une entrée

Une entrée appartient à un chapitre, garde toutes ses versions (qui l'a changée, pourquoi) et la
liste des phrases du transcript qui la fondent. `analyser` ne rend pas des entrées mais des
opérations bornées par un schéma, sur les entrées du chapitre en cours et sur les questions
encore ouvertes, désignées par leur identifiant : `creer`, `preciser`, `fermer`, `fusionner`,
`retirer`. `appliquer`, qui est du code, tient les règles que le modèle ne peut pas contourner :

- une entrée qu'une personne a prise n'est plus réécrite, la précision devient une proposition ;
- une précision qui ne change que la formulation est ignorée ;
- une entrée d'un chapitre clos est hors de portée, sauf une question, qui peut encore être fermée ;
- la phrase citée est recherchée dans le morceau : une citation introuvable est signalée ;
- un chapitre de moins de trois minutes n'est pas coupé. Un chapitre se ferme quand un changement
  de sujet est détecté ou à la fin de la réunion ; une réunion sur un seul thème n'en a qu'un.

### Principes

- **Le modèle juge, le code route.** `analyser` et `interpreter` appellent le modèle, avec une
  sortie bornée par un schéma. Toutes les arêtes sont du code. Ce qu'une entrée peut déclencher
  dépend du chemin qu'elle a suivi, pas d'une réponse du modèle.
- **Chaque appel au modèle est journalisé** (`journal.sqlite`) : entrée, sortie, modèle, version
  du prompt, durée. Un rejeu ressert les sorties enregistrées et suit exactement le même chemin.
- **L'état est sauvegardé à chaque pas** (`graph.sqlite`). Une entrée en attente survit à l'arrêt
  du programme, et un rejeu interrompu reprend au morceau suivant sans doublon.
- **Les effets de bord sont au bout du graphe, derrière une validation.** Un rejeu ne crée jamais
  d'issue et n'écrit que dans son propre dossier.
- **Le direct et le rejeu passent par le même point d'entrée** (`replay.Feeder`) : en direct, les
  prises de parole sont d'abord regroupées en tours comme le fait le transcript final, puis
  découpées en morceaux par le même code. Les tours ne sont pas identiques pour autant : le
  transcript final est refait sur les pistes entières.
- **Un clic, un ordre tapé et un ordre dicté lancent les mêmes commandes.** `interpreter` traduit
  la phrase en une commande parmi huit ; le code l'exécute comme il exécuterait le clic.
- **Les prompts sont des fichiers versionnés** (`graph/prompts/`), désignés par un réglage
  (`graph/settings/<nom>.json` : prompt, modèle, réflexion, taille des morceaux, seuil de confiance).

### Branches et permissions

| Nœud | Ce qu'il fait | Ce qu'il peut toucher |
|---|---|---|
| `analyser` | Appelle le modèle sur un morceau, avec le glossaire, un résumé glissant et les entrées en cours | Ollama en local |
| `appliquer` | Applique les opérations selon les règles ci-dessus, ouvre ou ferme un chapitre, repère les numéros cités | Rien |
| `chercher_references` | Demande à `gh` le titre et l'état d'une PR ou d'une issue | GitHub en lecture ; seul le numéro sort de la machine |
| `interpreter` | Traduit un ordre en une commande et un numéro d'entrée | Ollama en local |
| `rediger` | Lance `pi` avec le skill `issue` et l'extension `confine-issue.ts` | Lire la demande, écrire le brouillon, rien d'autre |
| `verifier_publication` | Refuse en rejeu, sans dépôt, après une tentative sans réponse, ou pour un sujet de sécurité vers un dépôt qui n'est pas privé | GitHub en lecture (visibilité du dépôt) |
| `creer_issue` | `gh issue create`, avec le texte affiché | GitHub en écriture : le seul nœud qui publie |

`creer_issue` n'est atteignable qu'après une validation, un brouillon et une demande explicite ;
aucun ordre vocal n'y mène. Le drapeau « sécurité » d'une entrée, posé par le modèle, se corrige
dans la page. Les ordres « lien » et « capture » lisent le presse-papiers (un lien web seulement)
et l'écran de cette machine ; rien n'en sort. Chaque branche rend aussi une phrase courte, `said`,
pensée pour un futur agent qui répondrait à voix haute.

### Rejouer et comparer

```sh
meeting replay ~/meetings/2026-12-10-point-hebdo                   # écrit replays/base/rapport.md
meeting replay ~/meetings/2026-12-10-point-hebdo --dashboard --speed 60   # déroule le rejeu à l'écran
meeting compare ~/meetings/2026-12-10-point-hebdo base autre       # ce que chaque réglage relève
```

Un rejeu écrit dans `<réunion>/replays/<réglage>/` et ne modifie ni le transcript ni le compte
rendu. Son rapport donne, par chapitre, les entrées et leurs passages, et en tête : le nombre de
précisions, de questions fermées, de doublons probables, de citations retrouvées, la durée
d'analyse et le retard qu'elle aurait eu en direct. À l'écran, le rejeu se met en pause, change de
vitesse et se parcourt d'une entrée à l'autre. `bench/graph-settings.md` garde les mesures.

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
- Les entrées relevées restent nombreuses et longues sur une réunion dense, et l'analyse d'un
  morceau prend plusieurs dizaines de secondes : une entrée apparaît une à quelques minutes après
  la phrase qui la fonde.
- Un ordre dicté met une dizaine de secondes à agir, davantage si l'analyse a du retard.
- Tous les autres participants partagent une piste : le transcript ne les distingue pas entre eux.
- Les deux pistes peuvent être décalées de quelques dixièmes de seconde l'une par rapport à l'autre.
- Si aucune parole n'est captée, aucun compte rendu n'est écrit.
- L'audio conservé n'est pas compressé : environ 230 Mo par heure de réunion pour les deux pistes.

## Ce qui n'a pas été vérifié

- **Le direct sur une vraie réunion.** L'assistant n'a tourné en direct que sur la réunion
  synthétique du test de bout en bout, qui dure trois minutes. Le regroupement des morceaux quand
  l'analyse prend du retard et la surveillance continue de la capture n'ont jamais été observés
  en conditions réelles.
- **Le retard en direct.** L'analyse d'un morceau prend 26 à 41 s en médiane sur les rejeux, 89 s
  au plus, une partie de ces mesures ayant été prise pendant que d'autres essais occupaient le
  modèle. S'y ajoute l'attente de la fin du morceau. À mesurer sur une vraie réunion.
- **La pertinence.** Sur la réunion la plus longue, le nouveau modèle garde 52 entrées ouvertes au
  lieu de 87, et les précisions que j'ai lues portent sur la bonne entrée. Le reste est à juger en
  lisant `replays/base/rapport.md` : c'est encore une entrée toutes les trois minutes, aux textes
  souvent longs (voir `bench/graph-settings.md`).
- **Le mot d'appel avec une vraie voix.** « OK ordinateur » est reconnu 48 fois sur 48 avec des voix
  de synthèse sur un son propre, et 6 fois sur 6 à travers le périphérique de bouclage du test, où
  « OK greffier », le premier choix, se faisait déformer. Ce bouclage abîme aussi la suite de la
  phrase : « valide l'entrée un » y ressort parfois méconnaissable, et l'ordre est alors classé
  « non compris », sans effet. Je ne sais pas ce qu'il en sera avec votre micro. Sans casque, la
  voix des autres peut aussi déclencher un ordre.
- **Les ordres « lien » et « capture d'écran »** ne sont testés qu'avec des doubles : ni le
  presse-papiers ni `screencapture` n'ont été appelés pour de vrai, et l'affichage d'une capture
  dans la page n'a pas été vu.
- **La création réelle d'une issue et la recherche d'un numéro cité.** `gh` n'a tourné que contre
  un double. La protection contre une double création après un délai dépassé est testée sur le
  graphe, pas contre GitHub.
- **La reprise du direct** après un arrêt de l'assistant en pleine réunion. La reprise est testée
  sur un rejeu ; en direct, l'assistant relancé relit la capture depuis le début et saute ce qui
  est déjà analysé, ce qui suppose que la transcription redonne les mêmes tours.
- **Le tableau de bord à l'écran** a été vérifié dans Chromium sur un rejeu synthétique : fil et
  chapitre, dernières phrases, entrées et passages, ordre exécuté, sélection d'une entrée. Les
  chapitres multiples, la proposition de mise à jour sur une entrée relue, la correction d'une
  phrase, l'état du son, les alertes de capture et la fenêtre de confirmation avant création ne
  l'ont pas été : ils ne sont couverts que par les tests de l'API.
- **Le filtre des mots inventés** sur du bruit n'est toujours pas réglé sur un vrai enregistrement.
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
action apparaissent dans le tableau de bord, valide l'action et fait rédiger son brouillon d'issue,
puis vérifie qu'un chapitre est titré, qu'une entrée a été précisée par la suite de la discussion
et que l'ordre « OK ordinateur, valide l'entrée un » dit dans la réunion a été exécuté.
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
