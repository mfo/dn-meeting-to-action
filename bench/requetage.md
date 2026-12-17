# Banc : qwen local écrit-il la bonne requête ?

Premier passage du goal `docs/goals/requetage-direct.md`, le 15 décembre 2026.

## Montage

- **Base** : `tps_development_reimport`, une copie locale complète (11,2 M de dossiers, 29 M de
  traitements, 95 000 démarches). Les vraies données s'arrêtent le jeudi 12 mars 2026 : le banc
  pose « on est le vendredi 13 mars 2026 ».
- **Contexte commun** (`requetage/contexte.md`) : date, fuseau, extrait de schéma, jointures,
  définitions de l'équipe reprises de la gazette, un exemple. Le même pour qwen et pour Claude.
- **12 questions** (`~/meetings/bench/requetage/questions.jsonl`, hors du dépôt), dont plusieurs
  tirées des réunions enregistrées.
- **Référence** : les requêtes écrites par Claude depuis le même contexte
  (`~/meetings/bench/requetage/claude.jsonl`).
  **Elles ne sont pas encore validées par un humain.**
- **Cage** : une seule instruction, `SELECT` ou `WITH`, liste de mots interdits, transaction
  `READ ONLY`, `statement_timeout` de 30 s.
- **Comparaison** : les nombres du résultat, ligne par ligne. Comptes exacts, taux à 0,1 près,
  colonnes en plus permises.

## Résultats

| Réglage | Justes | Délai médian | P95 | Remarque |
|---|---|---|---|---|
| `qwen4:35b-a3b`, sans réflexion, un essai | 9 / 12 | 1,9 s | 3,0 s | |
| `qwen4:35b-a3b`, réflexion, 2 essais de plus sur erreur | **12 / 12** | 5,8 s | 11,6 s | aucun nouvel essai utilisé |
| idem, second passage | **12 / 12** | 5,7 s | 14,8 s | |
| Claude (référence) | 12 / 12 | — | — | par construction |
| nœud `interroger` (`requetage-base`), 16 décembre | 11 / 12 | 5,5 s | 8,1 s | un appel par question ; rate q09 (heure d'été) |
| nœud `interroger` (`interroger-v2`), copie distante anonymisée, 17 décembre | 11 / 12 | 5,7 s | 9,7 s | un appel par question ; base 0,3 à 2,4 s, modèle 0,9 à 8,7 s ; rate q09 (heure d'été) |
| idem avec la règle de l'heure d'été, copie locale, 17 décembre | **12 / 12** | 6,3 s | 21,9 s | un appel par question ; q09 juste ; q04 passe 18 s dans la base |

Le délai compte l'appel au modèle et l'exécution de la requête, pas la transcription. Les requêtes
s'exécutent en 0 à 2 s sur la copie locale.

Sur la copie distante, les références donnent d'autres chiffres que sur la copie locale : chaque
taux se lit avec sa base. Un premier passage y avait raté q06 parce que la cage refusait le plan
de la requête récursive sur l'arbre des champs (coût estimé 1,1 × 10⁹, exécution en 2 s) : la cage
ne refuse plus qu'au-delà de 10¹⁰, et le timeout borne la durée.

Après ce passage, le contexte a gagné une règle : une borne qui recule de N mois se calcule en
heure de Paris avant la conversion en UTC. Elle vise l'échec de q09 : un 12 / 12 qui suivrait se
lit comme un réglage fait sur le banc lui-même, pas comme une preuve.

### Ce que qwen rate sans réflexion

- **Oublier une définition implicite** (q07, q12) : le filtre « dossier visible » quand la requête
  ne part pas de `dossiers`. Avec la réflexion, il l'applique.
- **Fuseau et heure d'été** (q09) : « depuis plus de six mois » calculé en retirant 6 mois après
  la conversion en UTC. L'écart d'une heure à cause du passage à l'heure d'été change le compte
  de 346 dossiers.

### Ce que le banc a corrigé chez nous, pas chez qwen

- Deux définitions ambiguës dans le contexte : les décisions comptent-elles les dossiers masqués ?
  « Depuis plus de six mois », à partir de quelle heure ? qwen avec réflexion a pris l'autre
  lecture, défendable. Les deux sont maintenant écrites dans `contexte.md`.
- Une référence fausse (q08 filtrait les dossiers masqués, contre la définition) et un
  comparateur qui appariait mal les lignes (q10).

### Le nœud du produit

`--node` pose les mêmes questions au nœud `interroger` de meeting-bot (`src/meeting_bot/assistant/requete.py`) :
son prompt (`interroger-v1`, le même contexte sans la date, que le code calcule), sa cage (qui ajoute
une limite de lignes et refuse les colonnes personnelles) et sa boucle. Les 12 références passent la
cage sans refus, à un coût estimé de 1,4 M au plus, loin du seuil de 5·10⁷. Le seul raté est q09,
l'écart d'heure d'été déjà vu : il n'est pas corrigé ici, pour ne pas tailler le prompt sur ces
12 questions.

## Ce que ça ne prouve pas encore

- **12 questions, pas 30**, et le contexte a été précisé après avoir vu les erreurs : risque de
  l'avoir taillé pour ces questions. Il faut des questions nouvelles, que ni le contexte ni les
  références n'ont vues.
- **La référence est celle de Claude** : 12/12 pour Claude est vrai par construction. Pour
  comparer vraiment qwen et Claude, il faut des références validées par un humain, puis noter
  les deux.
- **Les questions sont propres.** En réunion, elles arrivent déformées par la transcription, en
  morceaux, avec la démarche désignée trois tours plus tôt. Le prochain banc doit partir des tours
  du transcript, pas d'une question réécrite.
- **Questions encore faciles** : une ou deux tables, pas de `champs` (environ 1 Md de lignes),
  pas de valeurs saisies dans les formulaires, pas de conditions jsonb à interpréter.

## Suite

1. Porter le banc à 30 questions, dont 15 nouvelles écrites sans regarder ce contexte, avec leur
   référence validée par un humain.
2. Ajouter des questions dures : `champs`, conditions jsonb, révisions, comparaison à l'an dernier.
3. Rejouer à partir des tours bruts du transcript, avec le sujet du chapitre en contexte.
4. Garder `think: true` et le nouvel essai sur erreur comme réglage de départ du nœud `interroger`.

Commandes : `uv run python bench/requetage.py --think --retries 2 --name <nom>`, et par le nœud
`uv run python bench/requetage.py --node --setting requetage-base --name <nom>`. La base est
`BENCH_DB` (une chaîne de connexion libpq), par défaut `dbname=tps_development_reimport`.
