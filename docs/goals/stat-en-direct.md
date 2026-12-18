# Goal : repérer les moments où un chiffre aiderait, et le poser sur la frise

## Objectif

Pendant la réunion, quelqu'un dit une phrase qu'un chiffre de la base trancherait :

- une question : « on en a combien, des dossiers en correction ? » ;
- une estimation : « je crois qu'il y a genre 200 démarches qui utilisent ça » ;
- une hypothèse : « c'est rare, les titres de section conditionnés » ;
- une tâche : « faudrait sortir les chiffres de février sur la médaille ».

Personne ne dit « OK ordinateur ». meeting-bot repère la phrase, lance en arrière-plan le nœud
`interroger` du goal [requetage-direct](requetage-direct.md), puis fait deux choses :

- il pose une **pastille « chiffre »** sur la frise, au moment de la phrase, à côté des pastilles
  issue (cyan) et mail (magenta) ;
- il met une **carte « chiffre »** dans la pile. Elle porte le chiffre, la question comprise, la
  période, la source et la requête.

On reste dans la logique de la boîte vide : la carte est une proposition à traiter comme les autres.
On la garde pour le compte rendu, on la marque pas utile, ou on la remet à plus tard. Elle ne
publie rien et ne parle pas.

Tout reste local, comme dans le goal précédent : modèle Ollama, aucun modèle distant, base en
lecture seule. La base du banc, `tps_development_reimport`, est une copie complète de la
production (11,2 M de dossiers réels) : ses chiffres sont des agrégats, mais ils sortent par le
tunnel ngrok que `meeting start` ouvre à chaque réunion.

## Préalable

Ce goal commence quand [requetage-direct](requetage-direct.md) a :

- le nœud `interroger` ;
- la cage SQL testée ;
- un banc de requêtes dont les références sont **validées par un humain** et qui donne au moins
  80 % de chiffres justes.

Ici on ajoute **le déclenchement** et **l'affichage**, pas la requête.

Le banc de requêtes n'a pas besoin d'atteindre 30 questions avant de commencer : les passages
annotés pour ce goal portent chacun leur question autonome et leur requête de référence, tirées des
tours bruts du transcript, avec la démarche nommée quelques tours plus tôt. Ils complètent le banc
des requêtes en chemin, et c'est sur eux que se juge « chiffre juste ≥ 80 % ». Chaque taux est
donné avec sa base (« 11/12 », pas « 92 % »).

État au 16 décembre 2026 : `interroger` et sa cage existent (`requete.py`), ainsi que la commande
vocale `interroger_base` et la carte « chiffre ». Le banc a 12 questions, 11 justes par le nœud ;
**ses références restent à valider par un humain**. La base de web1 est une copie anonymisée :
elle peut servir, en lecture seule. Les participants des réunions enregistrées ont donné leur accord.

## Fini quand

Tous ces points sont vrais et vérifiés par une commande :

1. `uv run pytest` passe, avec des tests sur :
   - le routage d'une entrée `chiffre` vers `interroger` ;
   - les plafonds (voir « Ne pas noyer la pile ») ;
   - les gestes de la carte ;
   - le film sans base ;
   - ce qu'un invité reçoit : ni `/api/events`, ni requête, ni citation dans `/api/state` ;
   - l'accès à la base : lancé par `start`, coupé par `stop`, repris s'il est déjà ouvert, et une
     base injoignable qui laisse la réunion tourner sans cartes « chiffre ».
2. Le banc `bench/detection-chiffres.py` tourne sur les réunions enregistrées et son rapport
   `bench/detection-chiffres.md` donne, pour le réglage retenu :
   - **précision ≥ 80 %** : sur les cartes « chiffre » posées, au moins 8 sur 10 tombent sur un
     passage qu'un humain a marqué « un chiffre aiderait ici ». Une fausse carte coûte un geste,
     donc la précision passe avant le rappel.
   - **rappel ≥ 60 %** : au moins 6 passages marqués sur 10 ont leur carte.
   - **au plus une fausse carte par tranche de 20 minutes** de réunion.
   - **chiffre juste ≥ 80 %**, sur les passages détectés qui ont une requête de référence.
   - **délai** : 90 % des chiffres arrivent moins de 150 s après la phrase. On mesure jusqu'à la
     carte dans un état final (`chiffre`, `a_preciser`, `divergent` ou `sans_reponse`), pas jusqu'à
     la pastille hachurée. Pour comparaison, les cartes actuelles arrivent en 77 s médian et 134 s
     au 90ᵉ centile.
   - **pas de ralentissement des autres cartes** : `interroger` partage Ollama avec `analyser`. Sur
     les mêmes réunions, les cartes issue et mail gardent un 90ᵉ centile à moins de 10 % au-dessus
     de celui mesuré sans le type `chiffre`.
3. En film (`meeting replay --film <réunion>`), une réunion de test montre les pastilles « chiffre »
   à la bonne place et ses cartes, servies depuis `journal.jsonl` sans rappeler la base. Un rejeu
   sans `--film` refait l'analyse : une question réécrite autrement change la clé de l'effet
   `base_dev`, donc il rappelle la base, et c'est ce que fait le banc.
4. `notes.md` a une section « Chiffres cités », avec les cartes gardées.
5. Le README décrit la pastille, la carte, ses gestes et la nouvelle ligne du tableau « Branches et
   permissions ».

Si la précision n'atteint pas 80 % avec les leviers ci-dessous, s'arrêter et rendre le rapport du
banc, avec les fausses cartes classées, au lieu de baisser le seuil.

## Ce qui existe déjà, à réutiliser

- **`analyser`** (`graphs.py`, prompt `analyse-v6`, réglage `actions.json`) :
  - il rend des opérations `creer`, `preciser`, etc. sur des entrées typées `issue` ou `mail` ;
  - les types permis viennent de `setting.types` ;
  - `analyse-v6` dit aujourd'hui que « sortir des chiffres » précise une issue. Ce cas devient une
    carte « chiffre » quand la base peut répondre.
- **`appliquer`** : le code qui tient les règles. Le modèle juge, le code route.
- **`card_kind()`** et **`gestures()`** : ce qu'une entrée laisse à faire et les gestes permis
  selon son état.
- **La frise du tableau de bord** (`dashboard.html`) : les chapitres, les pastilles cyan et
  magenta, un clic qui met la carte en tête de pile, la partie en cours d'analyse hachurée.
- **`Port.call` et `OUTGOING`** (`log.py`) : l'effet `base_dev` du goal précédent est déjà
  enregistré, donc un rejeu le ressert.
- **Les réunions enregistrées**, `~/meetings/*/` (13 aujourd'hui). La réunion « gazette » du
  14 décembre et le point UX du 10 décembre parlent souvent de chiffres : ce sont les premières
  à annoter.

## Connexion à la base

La base n'est pas forcément sur cette machine : l'app reçoit ses paramètres, et `meeting start`
peut monter l'accès avant la réunion.

- **Les paramètres de connexion** viennent de l'environnement, lus par `config.py` :
  `MEETING_DB_URL` (une URL `postgresql://`, idéalement d'un rôle en lecture seule). Rien de
  secret dans le dépôt : ni URL, ni mot de passe, ni nom d'hôte.
- **La commande d'accès**, `MEETING_DB_TUNNEL`, est une commande shell fournie par l'humain (par
  exemple un tunnel SSH vers le port de la base). `meeting start` la lance détachée, comme le
  tunnel ngrok (`tunnel.py`), garde son pid dans l'état de la capture et attend que la base
  réponde ; `meeting stop` la coupe. Un accès déjà ouvert est repris et laissé ouvert.
- **Base injoignable au démarrage** : `start` le dit en une ligne et la réunion continue sans
  cartes « chiffre ». Le refus est journalisé (`chiffre_route`, motif `base_injoignable`).
- **Base perdue en cours de réunion** : la carte passe en `sans_reponse` avec la cause. Jamais de
  chiffre inventé, jamais de nouvel essai en boucle.
- La cage reste la même quelle que soit la base visée : une instruction, `READ ONLY`,
  `statement_timeout`. Et toujours **jamais la production** : si l'accès fourni mène à une
  réplique de production, ce goal s'arrête et le signale.

## Architecture attendue

1. **Un type d'entrée `chiffre`**, ajouté à `types` dans un nouveau réglage
   `graph/settings/chiffres.json` et décrit dans `analyse-v7.md`. Pour une entrée `chiffre`,
   l'opération `creer` porte en plus :
   - `question` : la question réécrite pour être autonome, avec la démarche et la période dont on
     parle ;
   - `forme` : `question`, `estimation`, `hypothese` ou `tache` ;
   - `valeur_dite` : le chiffre avancé à l'oral, s'il y en a un.

   La sortie reste bornée par le schéma, comme aujourd'hui.

2. **Le routage, dans `appliquer`, par le code.** Une entrée `chiffre` ne part vers `interroger`
   que si toutes ces conditions sont réunies :
   - sa confiance dépasse `min_confiance_chiffre`, un seuil propre à ce type ;
   - le plafond du chapitre n'est pas atteint ;
   - aucune carte du chapitre ne répond déjà à la même question. Comme pour les issues, le modèle
     voit les cartes « chiffre » du chapitre et rend `preciser` avec leur `id` plutôt que
     `creer` : c'est lui qui reconnaît une paraphrase, le code ne compare pas de textes.

   Sinon l'entrée est journalisée avec le motif du refus, sans carte.

3. **`interroger` en arrière-plan.** Il tourne hors du fil de l'analyse, comme `rediger`. Le
   morceau suivant n'attend pas le chiffre. Le prompt reçoit le sujet du chapitre et les derniers
   tours.

4. **La pastille sur la frise.**
   - Elle a une troisième couleur, et elle est posée **au moment de la phrase**, pas à l'arrivée du
     résultat.
   - Pendant la recherche, elle est hachurée, comme la partie en cours d'analyse.
   - Ensuite elle est pleine. Au survol ou au focus, elle montre le chiffre en une ligne.
   - Un clic met la carte en tête de pile.
   - Une carte écartée garde sa pastille, en pâle.

5. **La carte « chiffre » dans la pile.**
   - En tête, le chiffre en une phrase : « 22 967 dossiers renvoyés en correction en février ».
   - S'il y a eu une estimation, l'écart avec la `valeur_dite` : « dit : environ 30 000 ».
   - Dessous : la question comprise, la période, la date de la copie de dev, la durée, la requête
     (dépliable et modifiable ; « relancer » repasse par la cage), et la phrase d'origine à
     réécouter.
   - Les états, avec leurs gestes, dans `gestures()` :
     - `recherche` : aucun geste ;
     - `chiffre` : « Garder au compte rendu », « Pas utile », « Plus tard » ;
     - `a_preciser` : la carte dit ce qui manque (« quelle démarche ? ») et propose « Compléter »,
       qui reprend la commande `completer` existante ;
     - `divergent` : quand les essais ne donnent pas le même chiffre, la carte montre les deux et
       ne tranche pas ;
     - `sans_reponse` : la base ne sait pas répondre ou la cage a refusé. La carte le dit, montre la
       dernière requête, et n'invente jamais de chiffre.
   - Elle peut aussi « Joindre à une issue » : le chiffre et la requête vont dans le brouillon de
     l'issue du même chapitre.

6. **Le compte rendu.** Les cartes gardées vont dans `notes.md`, section « Chiffres cités » : le
   chiffre, la question, la période, la date de la copie et la requête. Les cartes non traitées
   vont avec les autres non traitées, comme aujourd'hui.

7. **Les événements du journal.**
   - `chiffre_detecte` : l'entrée, la forme, la confiance.
   - `chiffre_route` : envoyé, ou refusé avec son motif.
   - Les appels de `interroger` et le résultat de `base_dev`, déjà prévus.
   - Les gestes.

   `meeting replay --film` rejoue tout.

## Ne pas noyer la pile

Une pile qui se remplit de chiffres que personne n'a demandés trahit la boîte vide. Le code tient
ces règles, chacune réglable dans `chiffres.json` :

- au plus 3 cartes « chiffre » par chapitre et 1 par tranche de 3 minutes ;
- une même question dans un chapitre précise la carte existante au lieu d'en créer une (le
  modèle rend `preciser` avec son `id`) ;
- pas de carte pour un chiffre déjà donné à l'oral avec sa source, par exemple « d'après la
  gazette, c'est 105 000 » ;
- pas de carte quand la question porte sur ce que la base ne contient pas (Sentry, Matomo, un
  ressenti, un chiffre externe). Le prompt dit ce que la base contient, et le modèle répond
  `hors_base` ;
- si deux cartes « chiffre » de suite sont marquées pas utiles, le seuil de confiance monte pour la
  suite de la réunion. Ce changement est journalisé et visible dans le Journal.

## Faire comprendre le modèle local

On commence par `qwen4:35b-a3b` avec `analyse-v6` augmenté du type `chiffre`. C'est la ligne de
base. Ensuite, dans l'ordre, chaque levier est mesuré sur le banc :

1. **Des exemples dans le prompt** : 4 passages positifs et 4 négatifs piégeux, tirés des
   réunions annotées mais **hors** de celles du banc. Exemples de négatifs piégeux : un chiffre
   cité avec sa source, ou un « combien » qui porte sur un délai de livraison.
2. **Un seuil propre au type `chiffre`**, choisi sur la courbe précision–rappel du banc.
3. **Deux temps.** `analyser` repère seulement ; un second appel court confirme, avec la question
   réécrite et le schéma des tables en main. Ce second appel peut répondre `hors_base` ou
   `a_preciser`. Mesurer ce que la précision gagne et ce que le délai coûte.
4. **Un autre modèle local pour la confirmation seulement**, si les leviers 1 à 3 ne suffisent
   pas.

Claude reste un étalon hors produit. Sur les mêmes passages et avec le même prompt, ses
détections disent si l'échec vient du modèle ou de la consigne. Il n'est jamais appelé par
meeting-bot.

## Le banc

- **Aucune donnée de réunion dans le dépôt.** Les annotations et les questions tirées des réunions
  vivent dans `~/meetings/bench/`, hors du dépôt ; le dépôt ne garde que le code du banc, le
  rapport chiffré et des exemples fictifs. `bench/requetage/questions.jsonl`, qui contient déjà
  des questions tirées des réunions, y part aussi, et `.gitignore` refuse ces chemins.
- **`~/meetings/bench/detection-chiffres/annotations.jsonl`** : pour chaque réunion annotée, les tours où
  « un chiffre de la base aurait aidé ». Chaque tour porte sa forme, la question autonome attendue
  et, si possible, sa requête de référence, au format de `bench/requetage/`. Ce sont des
  annotations humaines. Viser au moins 40 passages positifs, sur au moins 5 réunions.
- **`bench/detection-chiffres.py`** :
  - il rejoue chaque réunion par `meeting replay`, avec les morceaux du journal ;
  - il relève les entrées `chiffre` et les compare aux annotations, à ±2 tours près ;
  - il mesure aussi le délai des cartes issue et mail, avec et sans le type `chiffre` ;
  - pour les vrais positifs qui ont une référence, il compare les chiffres avec le comparateur de
    `bench/requetage.py` ;
  - il mesure le délai entre la phrase et la carte.
- **`bench/detection-chiffres.md`** (sans citation de réunion : des comptes et des classes) :
  - un tableau par réglage : précision, rappel, fausses cartes par 20 min, chiffres justes, délai ;
  - Claude en dernière ligne ;
  - les fausses cartes et les passages manqués classés : chiffre déjà sourcé, hors base, question
    rhétorique, mauvaise démarche, mauvaise période.

## Garde-fous

Ceux du goal précédent restent :

- lecture seule ;
- la cage ;
- pas de colonne nominative ;
- un résultat réduit dans le prompt ;
- jamais la production.

S'y ajoutent :

- **Par le tunnel partagé**, la carte « chiffre » ne montre que le chiffre et la question, sans la
  requête ni la phrase d'origine. Les invités ne peuvent pas relancer une requête. Masquer dans la
  page ne suffit pas : aujourd'hui un invité lit tout GET, dont `/api/events` et
  `/api/events/<n>`, qui portent les entrées et sorties complètes des appels. Ce goal commence
  donc par fermer ces routes aux invités, et `/api/state` leur sert une carte « chiffre » sans
  requête ni citation. Un test le vérifie par l'en-tête `Host` d'un tunnel.
- **Une carte n'interrompt pas.** Pas de son, pas de notification système. Seule la région
  annoncée aux lecteurs d'écran dit « chiffre : … », comme pour une carte.
- **Un chiffre de la copie de dev est daté.** La carte dit toujours la date de la copie, et elle
  avertit quand la période demandée dépasse cette date (« la copie s'arrête au 12 mars »).

## Ce que l'humain doit fournir

- **L'annotation des réunions du banc**, la tâche la plus longue : relire les transcripts et
  marquer les passages où un chiffre aurait aidé. Un passage douteux est marqué « douteux » et
  sort du calcul.
- **La validation des requêtes de référence** des passages positifs.
- **L'accord des participants** avant d'utiliser une réunion enregistrée dans le banc.

## Pistes pour la suite (notées le 17 décembre 2026)

Sortir les chiffres pendant la réunion, c'est bien. Le tri des 70 passages montre deux suites.

1. **D'autres sources de données.** Plusieurs passages marqués négatifs parce que hors base
   auraient eu leur chiffre ailleurs. Chacune serait un outil de plus dans `interroger`, sans
   doute par MCP :
   - Skylight et Brevo : performances, envois de mails ;
   - Matomo : usage, par exemple l'écart web / mobile ;
   - Crisp : le support, ce que remontent les usagers (trois passages) ;
   - le code, exploré en direct, pour « comment ça marche aujourd'hui » ;
   - une recherche web, pour les questions générales.
   Le banc garde ces passages en négatif ; leur note dit quelle source aurait répondu.
2. **L'interface pendant la recherche.** Ne pas attendre le résultat pour montrer la carte :
   dès que la question est repérée, la carte annonce qu'on interroge la base, avec la question
   comprise. Elle se remplit ensuite, et peut dire où on en est (schéma lu, requête 1, requête 2…)
   et depuis combien de secondes. Aujourd'hui, la pastille est hachurée et la carte dit seulement
   « Recherche dans la base… », sans étapes ni durée ; à repenser avec les autres sources, qui n'auront
   pas toutes la même lenteur.

3. **À tester plus tard : un modèle de décision devant le LLM**, pour raccourcir le délai en
   direct. Décider s'il faut une carte, et de quel type, est une classification : un classifieur
   local (embeddings multilingues sur MLX et régression logistique, plus tard un petit modèle
   français affiné) répond en quelques millisecondes et donne une probabilité qu'on peut calibrer.
   Le LLM ne serait appelé que sur les candidats, pour rédiger la carte, la question autonome et
   le SQL. À mesurer dans le banc de détection, avec une validation croisée par réunion :
   (a) qwen seul, (b) le classifieur seul, (c) la cascade, où le classifieur filtre et qwen
   confirme. Gagné si (c) garde le rappel de (a) et divise le délai jusqu'à la carte. Préalables :
   des réunions annotées en entier, pas seulement des candidats présélectionnés, et une fenêtre
   de quelques tours en entrée, car « chiffre déjà cité » dépend de ce qui précède.

## Hors de ce goal

- Sentry, Skylight et Matomo : la même pastille et la même carte, d'autres outils dans
  `interroger`, dans un goal suivant.
- Répondre à voix haute.
- Les graphiques dans la carte : d'abord un chiffre ou un petit tableau de 10 lignes au plus.
