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
qu'à cette machine et ne charge rien d'extérieur. Des captures du direct et du rejeu sont dans
`docs/captures/`, et les maquettes qui ont servi de modèle dans `docs/maquettes/`.

- **La bande du direct**, collée en haut : l'heure, le chapitre et la sous-section en cours, la
  dernière phrase en grand avec qui parle. À droite, « Où en est l'IA » : jusqu'où elle a analysé,
  le morceau en cours d'analyse, son retard sur la réunion, la dernière entrée relevée.
- **Le fil de la réunion** : une frise dont toutes les lignes partagent le même axe de temps. Les
  chapitres sont des bandes à leur vraie largeur. Les sous-sections sont les morceaux analysés,
  titrés du sujet que le modèle leur a donné ; celui en cours d'analyse est hachuré. Viennent
  ensuite la parole de chacun, les entrées, et l'avancement de l'analyse. Le survol d'une
  sous-section dit si le modèle y voyait un changement de sujet, et s'il a été refusé parce que le
  chapitre était trop récent. Sous la frise, les sous-sections du chapitre choisi sont reprises en
  pastilles, avec leur titre complet.
- **En ce moment**, à gauche : les dernières phrases, la plus récente en haut. Chaque phrase se
  corrige ; la correction propose une ligne pour le glossaire.
- **Le chapitre**, à droite : ses entrées (décisions, actions, questions, sujets de ticket), la plus
  récente en haut, chacune avec les phrases exactes qui la fondent. Les questions restées en
  suspens sont rappelées en tête, quel que soit le chapitre où elles ont été posées.

Cliquer une sous-section filtre ce qui est dessous : ses phrases, ce que l'IA en a compris
(opérations appliquées et refusées avec leur raison, durée d'analyse, délai avant apparition) et
les entrées qui en viennent. Un second clic, ou Échap, lève le filtre. Une sous-section est
toujours un morceau, même court : pour les lire, zoomer sur un chapitre serait la suite.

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
- **Chaque appel au modèle est un événement** : texte envoyé, réponse brute, modèle, version du
  prompt, durée. Relire le journal ressert ces réponses et suit exactement le même chemin.
- **Tout changement est un événement**, écrit au journal avant d'être appliqué. Une entrée en
  attente survit à l'arrêt du programme, et un traitement interrompu reprend au morceau suivant
  sans doublon.
- **Les effets de bord sont au bout du graphe, derrière une validation.** Un rejeu ne crée jamais
  d'issue et n'écrit que dans son propre dossier.
- **Le direct et le retraitement passent par la même chaîne** (`process.Pipeline`), du son aux
  morceaux. `transcript.md`, lui, est refait à l'arrêt sur les pistes entières : ses tours ne sont
  pas ceux du journal.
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
| `order` | fait | Un ordre dicté ou tapé |
| `action` | fait | Un geste de la personne : valider, écarter, corriger, rattacher, noter, renommer, demander un brouillon ou une création |
| `utterance` | tiré | Une prise de parole transcrite |
| `turn` | tiré | Un tour de parole |
| `chunk` | tiré | Un morceau analysé, écrit au moment où son résultat est apparu |
| `model_call` | tiré | Un appel au modèle : nœud, prompt, texte envoyé, réponse brute, durée |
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
meeting evaluate ~/meetings/2026-12-10-point-hebdo autre                 # contre ce que vous avez validé ou écarté
```

Un retraitement écrit dans `replays/<réglage>-<étage>/` : son journal, son rapport, et
`evaluation.md`. Repartir de l'analyse ne refait pas la transcription. Vos clics de la réunion
d'origine y sont rejoués quand leur cible existe ; les autres sont comptés. Le rapport donne le
délai entre une phrase et l'apparition de son entrée, et la vitesse d'écoute soutenable : le
rapport entre la durée de la réunion et le temps passé par le modèle. L'évaluation compte les
entrées que vous aviez validées et qui sont retrouvées, celles que vous aviez écartées et qui
sont reproposées, et les nouvelles.

Une réunion enregistrée avant le journal en reçoit un, reconstruit depuis son transcript et
marqué comme tel : ses heures sont estimées, ses délais ne sont pas des mesures, et elle n'a pas
de clics. `meeting import fichier.m4a "Nom"` fabrique une réunion d'entraînement à partir d'un
fichier audio.

### Le port des effets

Tout ce qui touche l'extérieur passe par un seul endroit (`log.Port`) : `gh` en lecture et en
écriture, le presse-papiers, la capture d'écran, et la rédaction par `pi`. En direct, l'effet
s'exécute et son résultat est écrit au journal. En rejeu, en film ou en retraitement, ce qui sort
de la machine ou dépend de l'instant n'est jamais exécuté : son résultat enregistré est resservi,
ou l'effet est refusé. `pi` et le modèle, locaux, peuvent être rappelés. Les notifications de
macOS ne passent pas par le port : elles ne partent que des commandes `start`, `stop` et de la
surveillance de la capture, jamais d'un rejeu.

### Rejouer

`meeting replay <dossier>` ouvre le tableau de bord sur un retraitement. Le traitement avance en
tâche de fond, depuis le début, aussi vite que le modèle le permet ; la lecture n'est qu'un
curseur. Le son se joue dans la page (pistes mêlées, de ×0,5 à ×16), synchronisé avec le
transcript et les entrées. Sauter en arrière est immédiat. Sauter en avant dans une zone pas
encore analysée montre le transcript et le dit ; les entrées arrivent quand le traitement y
parvient.

- **Le lecteur**, collé en haut à la place de la bande du direct : lecture, curseur, vitesse, et le
  chapitre et la sous-section où se trouve le curseur. La frise montre toute la réunion ; seul le
  curseur bouge. Cliquer l'axe ou un chapitre y place le curseur.
- **La ligne « Analyse de l'IA »**, au bas de la frise : ce qui est transcrit, et l'analyse morceau
  par morceau (fait, en cours, en échec). Cliquer un morceau ouvre son appel au modèle.
- **Deux affichages** : « exploration » montre tout ce qui est traité ; « comme en direct » ne
  montre que ce qui était visible à l'instant du curseur : entrées dans leur version d'alors, et
  seulement les sous-sections dont l'analyse était déjà arrivée.
- **Le journal des événements**, en bas : filtrable par type. Un appel au modèle montre le texte
  exact envoyé, la réponse brute, la durée, et ce que le code en a fait, opérations refusées et
  raisons comprises. « Lignée » sur une entrée liste tout ce qui lui est arrivé.
- **Le film** (`--film`) relit le journal de la réunion elle-même, vos clics compris, sans rien
  recalculer, en lecture seule.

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
- Une entrée apparaît environ deux minutes après la phrase qui la fonde (102 et 118 s en médiane
  sur deux réunions retraitées, voir `bench/graph-settings.md`) : un morceau n'est analysé qu'une
  fois plein ou après une minute de silence, puis l'analyse prend 20 à 40 s.
- Les entrées relevées restent nombreuses et longues sur une réunion dense.
- Un ordre dicté met une dizaine de secondes à agir, davantage si l'analyse a du retard.
- Tous les autres participants partagent une piste : le transcript ne les distingue pas entre eux.
- Les deux pistes peuvent être décalées de quelques dixièmes de seconde l'une par rapport à l'autre.
- Si aucune parole n'est captée, aucun compte rendu n'est écrit.
- Le son conservé pèse de l'ordre de 100 Mo par heure de réunion pour les deux pistes.

## Ce qui n'a pas été vérifié

- **Le direct sur une vraie réunion.** L'assistant n'a tourné en direct que sur la réunion
  synthétique du test de bout en bout, qui dure trois minutes. Le regroupement des morceaux quand
  l'analyse prend du retard et la surveillance continue de la capture n'ont jamais été observés
  en conditions réelles.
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
- **À l'écran**, ont été vus : le rejeu depuis le son, le saut dans une zone pas encore analysée,
  la piste de traitement, l'inspecteur ouvert sur un appel au modèle. Un morceau en échec sur la
  piste, les alertes de capture et la fenêtre de confirmation avant création ne l'ont pas été.
- **Le mot d'appel avec une vraie voix.** « OK ordinateur » est reconnu 48 fois sur 48 avec des voix
  de synthèse sur un son propre, et 6 fois sur 6 à travers le périphérique de bouclage du test. Ce
  bouclage abîme parfois la suite de la phrase : l'ordre est alors classé « non compris », sans
  effet. Sans casque, la voix des autres peut aussi déclencher un ordre.
- **Lien du presse-papiers, capture d'écran, création réelle d'une issue, recherche d'un numéro
  cité** : uniquement contre des doubles.
- **La pertinence** reste à juger sur une vraie réunion. Le résumé glissant que le modèle tient
  grossit bien au-delà de ce qui lui est demandé ; seule sa fin lui est redonnée.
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
et que l'ordre « OK ordinateur, valide l'entrée un » dit dans la réunion a été exécuté. Après
l'arrêt, il vérifie que le son est conservé, que le journal seul redonne l'état final du direct,
que retraiter le son redonne les mêmes tours, et que le rapport et l'évaluation sont produits.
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
