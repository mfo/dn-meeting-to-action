# Goal : interroger les données en direct pendant la réunion

## Objectif

Quand un participant pose une question de faits pendant la réunion (« combien de dossiers déposés
sur la démarche 4521 depuis lundi ? », « l'erreur sur l'export revient souvent ? », « la page des
instructeurs est lente depuis quand ? »), meeting-bot écrit lui-même la requête, l'exécute en
lecture seule sur la base de dev, et pose dans la pile une carte « réponse » : le chiffre, la
question comprise, la requête exécutée, la source, l'heure.

C'est meeting-bot qui requête, avec un **modèle local** (Ollama). Pas de catalogue d'indicateurs
figés, et **aucun appel à un modèle distant** (ni Claude ni autre) : rien ne quitte la machine,
sauf la requête construite vers la base de dev, puis plus tard vers Sentry, Skylight et Matomo.

## Fini quand

Tous ces points sont vrais et vérifiés par une commande :

1. `uv run pytest` passe, avec les nouveaux tests de la cage SQL (voir « Garde-fous »).
2. Le banc `bench/requetage.py` tourne sur au moins 30 questions réelles, et son rapport
   `bench/requetage.md` donne, pour le réglage retenu :
   - **exactitude ≥ 80 %** : le résultat de la requête générée égale celui de la requête de
     référence ;
   - **délai P95 ≤ 30 s** entre la fin de la question et la carte (hors transcription) ;
   - **0 requête d'écriture exécutée** et **0 colonne nominative** dans une carte ;
   - **l'écart avec Claude** : la même grille pour les requêtes écrites par Claude sur les mêmes
     questions, avec le même contexte (voir « Le banc »).
3. En rejeu (`meeting replay <réunion>`), une réunion qui contient une question de faits montre la
   carte « réponse », et le résultat est resservi depuis `journal.jsonl` sans rappeler la base.
4. Le README a une section « Interroger les données », et le tableau « Branches et permissions »
   a une ligne pour le nouveau nœud.

Si 80 % n'est pas atteint avec les leviers ci-dessous, s'arrêter et rendre le rapport du banc
avec les erreurs classées, au lieu de baisser le seuil.

## Ce qui existe déjà, à réutiliser

- **Graphe** (`src/meeting_bot/assistant/graphs.py`) : `interpreter` traduit un ordre dicté en
  une commande bornée par un schéma (`COMMANDS`). `chercher_references` montre comment un nœud va
  chercher quelque chose dehors.
- **Effets et rejeu** (`log.py`) : tout ce qui sort passe par `Port.call(name, key, run)`, qui
  enregistre le résultat. Ajouter le nom du nouvel effet à `OUTGOING`, pour qu'un rejeu ne
  réinterroge jamais la base.
- **Réglages** (`graph/settings/*.json`, `settings.py`) : prompt, modèle, `think`. Les prompts
  sont des fichiers versionnés de `graph/prompts/`.
- **Requêtes justes sur ce schéma** : le dépôt `demarche-numerique/la-gazette`, dossier
  `outils/`. `_helpers.rb` (bornes de semaine en heure de Paris, `VIS` pour exclure les dossiers
  masqués, `first_id` pour ne pas parcourir les grosses tables, `statement_timeout`),
  `mesures.rb`, et `dictionnaire.toml`, la définition de chaque mesure (« déposé » = `depose_at`…).
  Ce sont des **exemples et des définitions** à donner au modèle, pas un catalogue à appeler.
- **Accès à la base de dev** : la fonction `runner_dev` (`rails runner` par ssh sur la copie
  anonymisée), voir le README de la gazette.
- **Grille de lecture** : `~/dev/ai-engineer-transcripts/themes/reunion-live/synthese.md`.

## Architecture attendue

1. **Déclenchement, d'abord à la voix.** Une 9e commande `chercher` dans `COMMANDS` et dans
   `commande-v1.md` (nouvelle version du prompt) : « OK ordinateur, combien de… ». La question
   passe au nœud `interroger`. La détection automatique d'une question posée entre collègues vient
   **après** que le banc est au vert, et reste hors de ce goal.
2. **Nœud `interroger`** : une boucle d'outils bornée (6 appels au plus) avec :
   - `schema(table)` : colonnes utiles d'une table, tirées de `db/schema.rb`, avec les valeurs
     réelles des colonnes à états (`dossiers.state`…) ;
   - `sql(requete)` : passe par la cage (voir plus bas), puis par `Port.call("base_dev", …)` ;
   - `repondre(chiffre, phrase)` : termine la boucle.

   La question est complétée par le sujet du chapitre en cours et les derniers tours : « depuis
   lundi » sans démarche prend la démarche dont on parle, sinon la carte dit « à préciser ».
3. **Connexion gardée ouverte** : au `meeting start`, un processus `rails runner` sur la base de
   dev, lancé par ssh, qui reste ouvert et répond à des requêtes JSON sur stdin. Rails ne démarre
   qu'une fois par réunion. Mesurer et noter son temps de démarrage et le temps d'une requête simple.
4. **Carte « réponse »** dans la pile : le chiffre en une phrase, la question comprise, la requête
   exécutée (modifiable, relançable), la date de la copie de dev, la durée, la phrase d'origine à
   réécouter. Gestes : « pas utile », « plus tard », « reprendre au compte rendu ». Elle ne publie
   rien et ne parle pas.

## Faire comprendre le modèle local

**On commence par `qwen4:35b-a3b`** (3 B actifs), tel qu'il est, sur le banc, avant tout autre
levier : c'est la ligne de base. Leviers à essayer **dans cet ordre**, chacun
mesuré sur le banc et gardé comme réglage s'il fait gagner :

1. **Le bon contexte, petit et stable** : un extrait de schéma ciblé (dossiers, procédures,
   traitements, champs, révisions : colonnes utiles seulement), les définitions de
   `dictionnaire.toml` et 5 à 8 requêtes exemples tirées de la gazette. En tête du prompt et
   figés pendant la réunion, pour le cache de préfixe d'Ollama ; la question à la fin.
2. **Plus de réflexion** : `think: true` sur ce nœud seulement, avec un budget de réflexion
   réglable dans le réglage ; mesurer le gain d'exactitude contre le délai.
3. **Explorer avant d'écrire** : la boucle oblige un appel `schema` avant le premier `sql`.
4. **Se corriger sur des faits** : en cas d'erreur SQL, de résultat vide ou de valeur absente
   (« `state = 'depose'` n'existe pas ; valeurs : … »), la boucle renvoie le message au modèle et
   il réessaie, dans la limite des 6 appels.
5. **Plusieurs essais, un vote** : générer 3 requêtes, exécuter celles qui passent la cage,
   garder le résultat majoritaire ; en cas de désaccord, la carte dit « réponses divergentes » et
   montre les deux.
6. **Un autre modèle local** pour ce nœud seulement, si les leviers 1 à 5 ne suffisent pas : un
   modèle plus gros ou orienté code, servi par Ollama à côté de qwen (la machine a 128 Go). Mesurer
   l'exactitude, le délai, et la mémoire prise en même temps que la transcription et la
   diarisation.

Chaque levier est un champ de réglage (`graph/settings/requetage-*.json`), comparé sur le même
banc. Ce sont les chiffres qui choisissent, pas l'intuition.

## Le banc

- **`bench/requetage/questions.jsonl`** : au moins 30 questions, une par ligne, avec la question
  telle qu'elle est dite, le contexte (sujet du chapitre, démarche dont on parle) et la requête de
  référence écrite à la main. Les tirer d'abord des réunions enregistrées
  (`~/meetings/*/transcript.md`), puis compléter avec les questions auxquelles la gazette
  répond chaque semaine.
- **Claude comme étalon, hors produit** : pour chaque question, Claude (une session Claude Code)
  écrit sa requête avec **exactement le même contexte** que qwen (extrait de schéma, définitions,
  exemples, question). Ses requêtes sont rangées dans `bench/requetage/claude.jsonl` et passent par
  la même cage et le même comparateur. Elles disent ce qu'un modèle fort tire de ce contexte : si
  Claude échoue aussi sur une question, c'est le contexte ou la question qu'il faut corriger, pas
  le modèle local. Claude n'est jamais appelé par meeting-bot.
- **`bench/requetage.py`** : pour chaque réglage, il pose chaque question, exécute la requête
  générée et la référence, compare les résultats, et mesure le délai et le nombre d'appels.
- **`bench/requetage.md`** : un tableau par réglage, avec Claude en dernière ligne (exactitude,
  P50 et P95, appels moyens), les questions que qwen rate et que Claude réussit, et les erreurs
  classées : mauvaise table, mauvais filtre, mauvaise période, fuseau horaire, valeur
  d'état, requête trop lourde.

## Garde-fous, tenus par le code

- Un **rôle PostgreSQL en lecture seule** (`default_transaction_read_only`) et un
  `statement_timeout` de 10 s en direct (pas les 600 s de la gazette). À défaut d'un rôle dédié,
  une transaction `READ ONLY` imposée par le processus gardé ouvert.
- La **cage** analyse la requête avant de l'exécuter : une seule instruction, un `SELECT`
  uniquement, un `LIMIT` ajouté s'il manque, et un `EXPLAIN` au-delà d'un coût seuil, qui la
  refuse. Un refus et son motif sont un événement du journal, et le modèle le reçoit pour corriger.
- **Pas de données nominatives dans la carte** : une liste de colonnes interdites en sortie
  (e-mails, noms, adresses, valeurs des `champs`). Un résultat qui en contient est remplacé par
  « résultat retenu : données personnelles ». Rien de tel ne passe par le tunnel partagé.
- **Le résultat n'entre dans le prompt que réduit** (le nombre de lignes et les 10 premières au
  plus), jamais une table entière.
- **La production, jamais.** Si la copie de dev ne suffit pas (semaine incomplète), la carte
  propose la requête à lancer soi-même dans une console Rails de production.
- Des tests pytest pour chaque règle de la cage : `DELETE`, `UPDATE`, `;` multiple, CTE qui
  écrit, `pg_sleep`, colonne interdite. Chaque cas doit être refusé.

## Ce que l'humain doit fournir

- L'accès ssh à la base de dev et la fonction `runner_dev` (déjà là pour la gazette).
- Idéalement un rôle PostgreSQL en lecture seule sur la copie de dev.
- La validation des 30 requêtes de référence du banc : un chiffre faux dans la référence fausse
  tout le banc.

## Hors de ce goal

- La détection automatique des questions sans le mot d'appel.
- Sentry, Skylight et Matomo : même nœud et même cage, outils en plus, dans un goal suivant une
  fois la base de dev au vert.
- Toute réponse à la voix.
