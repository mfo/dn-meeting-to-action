# meeting-bot

<img width="1727" alt="La pile en fin de rejeu, textes de la réunion masqués" src="docs/capture.png" />

Un assistant de réunion qui tourne entièrement sur ce Mac : il enregistre la réunion, la transcrit
au fil de l'eau, et en tire ce qu'il faut faire ensuite : des issues à créer et des mails à envoyer,
déjà rédigés, dans une pile que vous videz pendant ou après la réunion. Puis il rédige le compte
rendu. Aucun son ni aucun texte ne quitte la machine, sauf l'issue que vous créez ; un mail s'ouvre
dans votre propre messagerie, qui l'envoie.

> **Prévenez les participants.** Enregistrer et transcrire une réunion suppose que tout le monde le
> sache. Dites-le en début de réunion, et ne lancez pas la capture si quelqu'un s'y oppose.

## Ce qu'il produit

Un dossier par réunion dans `~/meetings/<date>-<nom>/` :

- `transcript.md` : les tours de parole horodatés, attribués à un locuteur reconnu à sa voix
  (« Locuteur 1 », « Locuteur 2 »…, ou le nom que vous lui avez donné) ;
- `notes.md` : résumé, décisions, actions faites par chapitre, actions non traitées ou pas utiles,
  questions ouvertes ;
- `actions.md` : les actions seules, en cases à cocher : les faites cochées, par chapitre ;
- `transcript-live.md` : le transcript provisoire écrit pendant la réunion ;
- `entrees.md` : les cartes de la réunion et ce qui en a été fait : faites, pas utiles, non traitées ;
- `propositions/` : les brouillons d'issue et de mail ;
- `assistant/journal.jsonl` : le journal d'événements de la réunion, d'où tout l'affichage se
  recalcule (voir plus bas) ;
- `audio/` : le son des deux pistes, compressé sans perte (flac) ;
- `replays/` : les retraitements, chacun avec son propre journal et son rapport.

Le son est toujours gardé : c'est de lui que repart tout retraitement. Rien ne le supprime, ni
commande ni délai ; c'est à vous de le faire quand vous n'en avez plus besoin.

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
meeting replay ~/meetings/2026-12-10-point-hebdo      # la rejoue dans le tableau de bord, son compris
meeting replay ~/meetings/2026-12-10-point-hebdo --film   # la revoit telle qu'elle a été vécue, clics compris
```

### Le tableau de bord

`meeting start` affiche son adresse, `http://127.0.0.1:8765/` par défaut. La page n'est servie
qu'à cette machine et ne charge rien d'extérieur. La maquette qui sert de modèle est dans
`docs/maquettes/`.

La page est une pile, sur le modèle de `docs/maquettes/pile-terminal.dc.html` :

- **En haut, collé** : le titre et une seule barre pour toute la réunion. Lecture (en rejeu), temps
  écoulé, chapitres en bande fine, et une pastille par carte au moment où elle a été dite : cyan
  pour une issue, magenta pour un mail. Cliquer une pastille met sa carte en tête de pile. En direct,
  la barre se remplit et la partie en cours d'analyse est hachurée.
- **Au centre, la pile** : une carte à la fois, les suivantes en retrait derrière. Chaque carte est
  une proposition déjà rédigée par `pi` dès qu'elle apparaît, quand l'analyse n'a plus rien en
  attente : le titre et la description d'une issue, ou le destinataire, la copie, la copie cachée,
  l'objet et le corps d'un mail. Tout se modifie dans la carte. Elle porte aussi son porteur (le
  locuteur), son échéance quand elle est dite, et la phrase d'origine, à réécouter.
- **Trois gestes** : « Pas utile », « Plus tard » (la carte repasse sous la pile), et l'action
  elle-même. Pour une issue, elle crée l'issue avec le texte affiché ; pour un mail, elle ouvre votre
  messagerie avec les cinq champs remplis (un lien `mailto:`), et c'est vous qui envoyez. Le dernier
  geste s'annule, sauf une issue créée. Les libellés de « Pas utile » et de l'action sont tirés au
  sort par carte ; leur nom pour un lecteur d'écran dit toujours ce qu'ils font.
- **« Passage autour »** : une case qui montre, dans la carte, les trois répliques d'avant et
  d'après la phrase d'origine, pour toutes les cartes.
- **Sous la barre** : la dernière phrase dite, avec ‹ › pour avancer ou reculer d'une réplique. Un
  clic ouvre dessous le transcript, la dernière phrase en premier ; le chapitre de la phrase lue est en gras dans la barre ; les
  répliques à l'origine d'une carte sont marquées, et un clic y place la lecture.
- **Quand la pile est vide** : le bilan, chaque carte dépliable sur sa phrase et son texte, et le
  résumé.

« Résumé » et « Journal », en haut à droite, s'ouvrent à la demande. Le résumé s'écrit à la fin de
la réunion, ou quand vous le demandez : il attend alors que l'analyse n'ait plus rien en attente.
Une seule région est annoncée aux lecteurs d'écran : quand une carte arrive et quand un geste est
fait. Le fond (une pluie de phrases et des robots qui se disputent) est décoratif et s'arrête quand
le système demande de réduire les animations.

### Partager le direct

Pour que des collègues suivent la pile, ouvrez un tunnel vers le tableau de bord, puis demandez le
lien invité :

```sh
ngrok http 8765   # dans un autre terminal
meeting share     # imprime https://….ngrok-free.app/?invite=…
```

Le lien ne fait que regarder : la page s'ouvre sans boutons, et le serveur refuse toute écriture
qui ne vient pas de cette machine. Hors de 127.0.0.1, rien ne s'ouvre sans le jeton invité, et le
jeton de la page locale n'est jamais servi. Le son, le transcript et les brouillons passent alors
par le tunnel : prévenez-en les participants, et coupez-le après la réunion. `meeting share <url>`
accepte un autre tunnel que ngrok.

### À la voix

Dites le mot d'appel puis un ordre : « OK ordinateur, écarte la une ». Tout participant peut donner
un ordre ; l'ordre garde qui l'a dit. Le mot d'appel se règle avec `MEETING_WAKE_WORD`. Les ordres
compris : retenir une carte, la marquer pas utile, la compléter avec ce qui vient d'être dit,
préparer son brouillon, ouvrir un nouveau sujet, lui joindre le lien du presse-papiers, interroger
la base (ci-dessous). Rien ne se publie à la voix : créer une issue ou ouvrir un mail reste un
clic.

L'ordre est reconnu dans le transcript : comptez une dizaine de secondes entre la phrase et son
effet. Ce qui est dit avant le mot d'appel, dans la même phrase, est analysé comme le reste.

### Des chiffres de la base

« OK ordinateur, interroge la base : combien de dossiers renvoyés en correction le mois dernier ? »
pose une carte « chiffre » dans la pile, et une pastille jaune sur la barre, hachurée tant que la
requête tourne. Le modèle local écrit la requête SQL, la corrige s'il le faut, puis la carte montre
le chiffre en une phrase, la question comprise, la date de la copie et la requête. Elle avertit
quand la période demandée dépasse la fin de la copie. Ses gestes : garder au compte rendu, pas
utile, plus tard. Les chiffres gardés sont cités dans `notes.md`, avec leur question et leur requête.

Avec le réglage `chiffres` (`MEETING_GRAPH_SETTING=chiffres`), l'analyse repère aussi seule les
phrases qu'un chiffre trancherait : une question, une estimation, une hypothèse ou une tâche. Le
code écarte ce qui est hors de la base, un chiffre déjà cité avec sa source, une confiance sous 0,7,
et plafonne à 3 chiffres par chapitre et un par tranche de 3 minutes. Deux cartes chiffre de suite
marquées pas utiles relèvent le seuil.

La base doit être une copie, jamais la production. Chaque requête passe une cage : une seule
instruction `SELECT` ou `WITH`, aucune colonne qui désigne une personne ou un secret (nom, e-mail,
adresse, jeton, sexe, lieu de naissance…), au plus 200 lignes, une transaction en lecture seule
coupée après `MEETING_DB_TIMEOUT_S` secondes. `meeting start` ouvre l'accès par la commande de
`MEETING_DB_TUNNEL` s'il le faut, `meeting stop` le referme. Sans `MEETING_DB_URL`, la carte dit
qu'aucune base n'est joignable. Par le lien invité, une carte chiffre montre le chiffre et la
question, pas la requête ni qui l'a dit, et le journal reste fermé.

Deux bancs mesurent ces choix, sur des données qui restent dans `~/meetings/bench/`, hors du
dépôt : `bench/requetage.py --node` (le SQL écrit par le nœud, rapport dans `bench/requetage.md`)
et `bench/detection_chiffres.py` (les phrases repérées, contre des passages annotés à la main).
`bench/valider.py` prépare et relit la validation humaine des références et des passages.

Tout est sauvegardé à chaque pas : si l'assistant s'arrête, `meeting dashboard <dossier>` retrouve
les cartes, les gestes et les brouillons. À `meeting stop`, l'assistant finit d'analyser la fin de
la réunion et écrit le résumé, puis le compte rendu ne reprend comme actions que les cartes faites,
et liste les autres à part. Le tableau de bord reste ouvert jusqu'à la réunion suivante.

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

Réglages par variables d'environnement, avec leurs valeurs par défaut. Ils peuvent aussi vivre dans
un fichier `.env` à la racine du dépôt, ignoré par git : `cp .env.example .env`, puis décommentez
ce que vous changez. Une variable déjà présente dans l'environnement l'emporte sur le fichier.

| Variable | Défaut |
|---|---|
| `MEETING_HOME` | `~/meetings` |
| `MEETING_OTHERS_DEVICE` | `BlackHole 2ch` |
| `MEETING_ME_DEVICE` | `Micro MacBook Pro` |
| `MEETING_OUTPUT_DEVICES` | `Périphérique à sortie multiple,Multi-Output Device,BlackHole 2ch` |
| `MEETING_ASR_MODEL` | `mlx-community/cohere-transcribe-2.0-bf16` |
| `MEETING_LLM_MODEL` | `qwen4:35b-a3b` |
| `MEETING_GH_REPO` | `demarche-numerique/demarche.numerique.gouv.fr` : le dépôt des issues, et celui où les numéros cités sont cherchés (seul le numéro sort) ; vide pour aucun des deux |
| `MEETING_GRAPH_SETTING` | `actions` (issues et mails, `analyse-v6`) ; `base` garde l'analyse d'avant |
| `MEETING_PORT` | `8765` |
| `MEETING_WAKE_WORD` | `OK ordinateur` |
| `MEETING_DIARIZATION` | `on` : la voix dit qui parle ; `off` : un locuteur par piste |
| `MEETING_DIARIZATION_MODEL` | `mlx-community/diar_streaming_sortformer_4spk-v2.1-fp16` |
| `MEETING_DB_URL` | vide : l'URL de la copie de la base, pour `psql` ; vide pour aucune base |
| `MEETING_DB_TUNNEL` | vide : la commande qui ouvre l'accès à la base, lancée par `meeting start` |
| `MEETING_DB_TIMEOUT_S` | `10` : au-delà, une requête est coupée |
| `MEETING_DB_MAX_COST` | `1e10` : un plan estimé plus cher est refusé (l'estimation ne prédit pas la durée) |
| `MEETING_DB_COPY_END` | vide : le dernier jour que la copie contient, `AAAA-MM-JJ` |
| `MEETING_QUERY_SETTING` | `requetage-base` : prompt et bornes du nœud `interroger` |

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

## Qui parle

Chaque piste passe, segment par segment, dans un modèle de diarisation en flux (Sortformer, via
`mlx-audio`, choisi dans `bench/diarisation.md`). Chaque prise de parole reçoit le locuteur qui la
couvre le plus, numéroté dans l'ordre où les voix apparaissent, et la part qu'il couvre comme
confiance ; sous 0,5, la page affiche « Locuteur N ? ». Une prise que le modèle ne place pas garde
le locuteur de sa piste. Le micro peut porter plusieurs voix, en salle par exemple ; au-delà de
quatre voix sur une piste, le modèle les confond.

Rien de la voix n'est gardé : le cache du modèle ne vit qu'en mémoire, le temps de la réunion, et le
journal ne retient que l'identifiant et la confiance. Il n'y a pas de reconnaissance d'une réunion
à l'autre. Dans le transcript de la page, un clic sur un locuteur lui donne un nom ou le fond dans un
autre ; ces gestes sont des faits du journal et le nom s'applique partout, compte rendu compris.
Si le calcul ne suit plus le son, le direct continue avec un locuteur par piste et le signale.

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

Chaque issue ou mail ouvre son propre fil dans le graphe d'une carte, qui attend vos gestes :

```mermaid
graph LR
  debut([carte]) --> attendre
  attendre -.->|préparer, reprendre| rediger --> attendre
  attendre -.->|modifier| enregistrer_brouillon --> attendre
  attendre -.->|pas utile| ecarter --> attendre
  attendre -.->|plus tard| remettre --> attendre
  attendre -.->|mail ouvert| ouvrir_mail --> attendre
  attendre -.->|annuler| annuler --> attendre
  attendre -.->|créer l'issue| verifier_publication
  verifier_publication -.->|refus| attendre
  verifier_publication -.->|accord| creer_issue
  creer_issue -.->|échec| attendre
  creer_issue -.->|créée| fin([fin])
```

Le code dit quels gestes une carte accepte dans son état : rien pendant la rédaction, seulement
« annuler » après « pas utile » ou « mail ouvert », et l'action finale seulement une fois rédigée.

### Ce qu'est une entrée

Une entrée appartient à un chapitre, garde toutes ses versions (qui l'a changée, pourquoi) et la
liste des phrases du transcript qui la fondent. `analyser` ne rend pas des entrées mais des
opérations bornées par un schéma, sur les entrées du chapitre en cours et sur les questions
encore ouvertes, désignées par leur identifiant : `creer`, `preciser`, `fermer`, `fusionner`,
`retirer`. `appliquer`, qui est du code, tient les règles que le modèle ne peut pas contourner :

- une carte qu'une personne a prise (modifiée, faite, marquée pas utile) n'est plus touchée par le
  modèle : elle n'est même plus dans ce qu'il peut modifier ;
- une précision qui ne change que la formulation est ignorée ;
- une entrée d'un chapitre clos est hors de portée, sauf une question, qui peut encore être fermée ;
- la phrase citée est recherchée dans le morceau : une citation introuvable est signalée ;
- un chapitre de moins de trois minutes n'est pas coupé. Un chapitre se ferme quand un changement
  de sujet est détecté ou à la fin de la réunion ; une réunion sur un seul thème n'en a qu'un.

### Principes

- **Le modèle juge, le code route.** `analyser` et `interpreter` appellent le modèle, avec une
  sortie bornée par un schéma. Toutes les arêtes sont du code. Ce qu'une entrée peut déclencher
  dépend du chemin qu'elle a suivi, pas d'une réponse du modèle.
- **Chaque appel au modèle est un événement** : texte envoyé, réponse brute, modèle, version du
  prompt, durée. Relire le journal ressert ces réponses et suit exactement le même chemin.
- **Tout changement est un événement**, écrit au journal avant d'être appliqué. Une entrée en
  attente survit à l'arrêt du programme, et un traitement interrompu reprend au morceau suivant
  sans doublon.
- **Les effets de bord sont au bout du graphe, derrière un clic.** Un rejeu ne crée jamais
  d'issue et n'écrit que dans son propre dossier.
- **Le direct et le retraitement passent par la même chaîne** (`process.Pipeline`), du son aux
  morceaux. `transcript.md`, lui, est refait à l'arrêt sur les pistes entières : ses tours ne sont
  pas ceux du journal.
- **Un clic et un ordre dicté lancent les mêmes commandes.** `interpreter` traduit la phrase en
  une commande parmi huit ; le code l'exécute comme il exécuterait le clic.
- **Les prompts sont des fichiers versionnés** (`graph/prompts/`), désignés par un réglage
  (`graph/settings/<nom>.json` : prompt, modèle, réflexion, taille des morceaux, seuil de confiance).

### Branches et permissions

| Nœud | Ce qu'il fait | Ce qu'il peut toucher |
|---|---|---|
| `analyser` | Appelle le modèle sur un morceau, avec le glossaire, les titres des chapitres et les entrées déjà relevées | Ollama en local |
| `appliquer` | Applique les opérations selon les règles ci-dessus, ouvre ou ferme un chapitre, repère les numéros cités | Rien |
| `chercher_references` | Demande à `gh` le titre et l'état d'une PR ou d'une issue | GitHub en lecture ; seul le numéro sort de la machine |
| `interpreter` | Traduit un ordre en une commande et un numéro d'entrée | Ollama en local |
| `rediger` | Lance `pi` avec le skill `issue` ou `mail` et l'extension `confine-issue.ts` | Lire la demande, écrire le brouillon, rien d'autre |
| `verifier_publication` | Refuse en rejeu, sans dépôt, après une tentative sans réponse, ou pour un sujet de sécurité vers un dépôt qui n'est pas privé | GitHub en lecture (visibilité du dépôt) |
| `creer_issue` | `gh issue create`, avec le texte affiché | GitHub en écriture : le seul nœud qui publie |

`creer_issue` n'est atteignable qu'avec un brouillon et un clic ; aucun ordre vocal n'y mène. Un
mail ne passe par aucun nœud qui publie : la page l'ouvre dans votre messagerie. Le drapeau
« sécurité » d'une carte est posé par le modèle. L'ordre « lien » lit le presse-papiers
(un lien web seulement) ; rien n'en sort. La rédaction et
la création d'issue rendent aussi une phrase courte, `said`, pensée pour un futur agent qui
répondrait à voix haute.

### Le journal d'événements

`journal.jsonl` est la seule source de vérité d'une réunion : un fichier en ajout seul, une ligne
par événement, avec son type, l'heure réelle, la position dans la réunion et son contenu. Ouvrir
une réunion, c'est relire son journal à travers les graphes, le modèle et les effets étant
répondus par le journal lui-même. Il n'y a plus de sauvegarde LangGraph sur disque ni de fichiers
annexes : l'état des graphes ne vit qu'en mémoire, et l'état à un instant passé se retrouve en
s'arrêtant à cet endroit du journal.

| Type | Famille | Ce qu'il dit |
|---|---|---|
| `meeting` | fait | L'en-tête : réglage, modèles, d'où vient ce journal ; puis la fin d'un retraitement |
| `segment` | fait | Un segment de son reçu sur une piste |
| `capture` | fait | Une alerte de capture qui apparaît ou disparaît, avec le niveau des pistes |
| `order` | fait | Un ordre dicté, avec le locuteur qui l'a donné |
| `action` | fait | Un geste : brouillon, modification, création, mail ouvert, pas utile, plus tard, annulation, résumé demandé, ou une retouche (rattacher, noter, renommer) ; les brouillons lancés par l'assistant portent `by: auto` |
| `speaker_named`, `speakers_merged` | fait | Un nom donné à une voix, deux voix reconnues comme une seule, depuis le transcript de la page |
| `utterance` | tiré | Une prise de parole transcrite, avec sa piste et son locuteur (`speaker` : identifiant, source, confiance) |
| `turn` | tiré | Un tour de parole |
| `chunk` | tiré | Un morceau analysé, écrit au moment où son résultat est apparu |
| `model_call` | tiré | Un appel au modèle : nœud, prompt, texte envoyé, réponse brute, durée, jetons et temps de réflexion estimé |
| `operation` | tiré | Une opération demandée par le modèle : appliquée ou refusée, et pourquoi |
| `understood` | tiré | Un ordre interprété et ce qui en a été fait |
| `effect` | tiré | Le résultat d'un effet de bord, ou son échec |

Le format porte un numéro de version (`v`). Un type inconnu ou une ligne tronquée par un arrêt
brutal sont ignorés. La reconstruction suit l'ordre du journal, pas les fichiers du moment : un
journal se relit même si le glossaire ou un prompt a changé depuis.

### Les étages

Son → prises de parole → tours → morceaux → opérations → état. Le direct et tout retraitement
passent par le même code (`process.py`), qui ne regarde que le temps de la réunion, jamais
l'horloge : retranscrire le même son à pleine vitesse redonne les mêmes tours et les mêmes
morceaux. L'en-tête d'un journal note ce dont il dépend : modèle de transcription, empreinte du
glossaire, réglage du graphe, prompt, modèle, étage de départ et journal d'origine.

```sh
meeting reprocess ~/meetings/2026-12-10-point-hebdo                      # depuis les tours déjà transcrits
meeting reprocess ~/meetings/2026-12-10-point-hebdo --from transcription # depuis le son
meeting reprocess ~/meetings/2026-12-10-point-hebdo --setting autre      # avec un autre réglage du graphe
meeting evaluate ~/meetings/2026-12-10-point-hebdo autre                 # contre ce que vous avez fait ou jugé pas utile
```

Un retraitement écrit dans `replays/<réglage>-<étage>/` : son journal, son rapport, et
`evaluation.md`. Repartir de l'analyse ne refait pas la transcription. Vos gestes de la réunion
d'origine y sont rejoués quand leur cible existe ; les autres sont comptés. Les brouillons lancés
par l'assistant ne sont pas rejoués. Le rapport donne le
délai entre une phrase et l'apparition de son entrée, et la vitesse d'écoute soutenable : le
rapport entre la durée de la réunion et le temps passé par le modèle. L'évaluation compte les
cartes que vous aviez faites et qui sont retrouvées, celles que vous aviez jugées pas utiles et
qui sont reproposées, et les nouvelles.

Une réunion enregistrée avant le journal en reçoit un, reconstruit depuis son transcript et
marqué comme tel : ses heures sont estimées, ses délais ne sont pas des mesures, et elle n'a pas
de clics. `meeting import fichier.m4a "Nom"` fabrique une réunion d'entraînement à partir d'un
fichier audio.

### Le port des effets

Tout ce qui touche l'extérieur passe par un seul endroit (`log.Port`) : `gh` en lecture et en
écriture, le presse-papiers, et la rédaction par `pi`. En direct, l'effet
s'exécute et son résultat est écrit au journal. En rejeu, en film ou en retraitement, ce qui sort
de la machine ou dépend de l'instant n'est jamais exécuté : son résultat enregistré est resservi,
ou l'effet est refusé. `pi` et le modèle, locaux, peuvent être rappelés. Les notifications de
macOS ne passent pas par le port : elles ne partent que des commandes `start`, `stop` et de la
surveillance de la capture, jamais d'un rejeu.

### Rejouer

`meeting replay <dossier>` ouvre le tableau de bord sur un retraitement. Le traitement avance en
tâche de fond, depuis le début, aussi vite que le modèle le permet ; la lecture n'est qu'un
curseur. Le son se joue dans la page (pistes mêlées, de ×0,5 à ×16), synchronisé avec le
transcript et les cartes. Les cartes arrivent quand le traitement atteint leur moment.

La page est la même qu'en direct : la barre du haut joue le son et sert de curseur, un geste fait
en rejeu est daté à l'endroit du curseur, et un ordre dicté s'affiche à partir du moment où il a été
dit. Le journal des événements, ouvert par « Journal », montre pour un appel au modèle le texte
exact envoyé, la réponse brute, la durée et ce que le code en a fait. Le film (`--film`) relit le
journal de la réunion elle-même, gestes compris, en lecture seule.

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
- Une carte apparaît plus d'une minute après la phrase qui la fonde : 77 s en médiane et 134 s au
  90e centile sur le direct d'un daily, avec l'analyse d'avant (`base`). Un morceau n'est analysé
  qu'une fois plein ou après une minute de silence. Le réglage `actions` n'écrit plus de résumé à
  chaque morceau, ce qui devrait raccourcir l'analyse : ce n'est pas encore mesuré.
- Les entrées relevées restent nombreuses et longues sur une réunion dense.
- Un ordre dicté met une dizaine de secondes à agir, davantage si l'analyse a du retard.
- Les voix sont reconnues au mieux : sur la réunion de test, trois voix de synthèse, toutes les
  prises de parole sont attribuées à la bonne personne ; sur une vraie visio, des voix proches ou
  un son dégradé se confondent. Une prise très courte reste souvent attribuée à sa piste.
- Les deux pistes peuvent être décalées de quelques dixièmes de seconde l'une par rapport à l'autre.
- Si aucune parole n'est captée, aucun compte rendu n'est écrit.
- Le son conservé pèse de l'ordre de 100 Mo par heure de réunion pour les deux pistes.

## Ce qui n'a pas été vérifié

- **La pile sur une vraie réunion.** Le direct a tourné sur de vraies réunions avec l'analyse
  d'avant ; la pile, l'analyse `actions` et la rédaction des cartes en arrière-plan n'ont tourné que
  sur la réunion synthétique du test de bout en bout.
- **Le film et l'évaluation sur de vrais clics.** Aucune vraie réunion n'a encore de journal
  d'origine : les trois du 10 décembre ont un journal reconstruit depuis leur transcript, sans son,
  sans clics, aux heures estimées. Le film et l'évaluation n'ont tourné que sur la réunion
  synthétique, avec une poignée de clics.
- **« Mêmes tours qu'en direct ».** Retraiter le son de la réunion synthétique redonne exactement
  ses tours. Sur une réunion longue, un décalage entre les deux pistes pendant la capture pourrait
  fermer un tour à un autre endroit : ce n'est pas mesuré.
- **La vitesse d'écoute soutenable** n'est mesurée que sur la réunion d'entraînement, 40 minutes à
  une seule voix sans aucune entrée : ×7. Une réunion dense fera moins.
- **Le son dans la page.** Le lecteur avance et se cale au bon endroit dans Chromium ; personne ne
  l'a écouté. Safari et Firefox n'ont pas été essayés.
- **À l'écran**, ont été vus sur la réunion de test : la pile en direct et en rejeu, les gestes,
  le passage autour, le transcript ouvert, le chapitre en cours dans la barre, le nommage d'une
  voix, une alerte de capture. Le film d'une vraie réunion, la création réelle d'une issue et le
  journal ouvert sur un appel au modèle ne l'ont pas été depuis la pile.
- **Le mot d'appel avec une vraie voix.** « OK ordinateur » est reconnu 48 fois sur 48 avec des voix
  de synthèse sur un son propre, et 6 fois sur 6 à travers le périphérique de bouclage du test. Ce
  bouclage abîme parfois la suite de la phrase : l'ordre est alors classé « non compris », sans
  effet. Comme tout participant peut donner un ordre, sans casque la visio peut aussi en déclencher.
- **Lien du presse-papiers, création réelle d'une issue, recherche d'un numéro
  cité** : uniquement contre des doubles.
- **La pertinence** reste à juger sur une vraie réunion : « pas utile » est l'étiquette qui permettra
  de la mesurer.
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
remplace le micro, pour un test silencieux). Pendant la capture, il attend une issue et un mail,
rédigés en arrière-plan, ouvre le mail et marque une autre carte pas utile, puis vérifie qu'un
chapitre est titré et que l'ordre « OK ordinateur, valide l'entrée un » dit dans la réunion a été
exécuté. Après l'arrêt, il vérifie que l'annonce de la migration de la recette est devenue un mail,
que `entrees.md` range le mail ouvert parmi les faites, que le son est conservé, que le journal
seul redonne l'état final du direct, que retraiter le son redonne les mêmes tours, et que le
rapport et l'évaluation sont produits.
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
