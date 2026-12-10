# Choix du réglage du graphe

Mesures du 10 décembre 2026 sur un M5 Max, avec `meeting replay` et `meeting compare` sur trois
réunions réelles. Ce fichier ne garde que des comptes et des durées : le contenu des réunions reste
dans leurs dossiers (`replays/<réglage>/rapport.md`, `replays/comparaison-*.md`).

## Les réglages essayés

| Réglage | Prompt | Réflexion | Morceau (tours ou caractères) |
|---|---|---|---|
| `v1` | analyse-v1 | non | 6 ou 2 500 |
| `v2` | analyse-v2 | non | 6 ou 2 500 |
| `v2-think` | analyse-v2 | oui | 6 ou 2 500 |
| `v2-large` | analyse-v2 | non | 12 ou 5 000 |
| `v3` (= `base`) | analyse-v3 | oui | 8 ou 3 500 |
| `v3-large` | analyse-v3 | oui | 12 ou 5 000 |
| `v3-fast` | analyse-v3 | non | 12 ou 5 000 |

Le prompt v2 ajoute qu'une proposition formulée comme une question est un sujet de ticket. Le
prompt v3 ajoute qu'un constat ou le récit de ce qui est fait n'est pas une entrée, et demande de
vérifier le sens de chaque entrée.

## Garde-fou : une réunion de 55 minutes dont on connaît deux attendus

Attendus : un sujet de ticket de sécurité, proposé sous forme de question, et une action de
vérification.

| Réglage | Entrées | Action retrouvée | Sujet de sécurité | Retard médian | Retard maximal |
|---|---|---|---|---|---|
| `v1` | 4 | oui | non relevé | 3,5 s | 4,9 s |
| `v2` | 13 | oui | relevé à contresens | 3,7 s | 5,7 s |
| `v2-think` | 15 | oui | juste, sujet non nommé | 16,6 s | 24,8 s |
| `v2-large` | 9 | oui | juste | 5,0 s | 5,9 s |
| `v3` | 7 | oui | juste | 12,4 s | 21,5 s |
| `v3-large` | 5 | oui | juste | 16,1 s | 24,6 s |
| `v3-fast` | 6 | classée en ticket | relevé à contresens | 4,2 s | 5,5 s |

`v1` a été mesuré avant que les tours très courts (« Merci. ») cessent de compter dans la taille
d'un morceau : 13 morceaux au lieu de 6.

Sans réflexion, le modèle inverse deux fois sur trois le sens de la proposition (il écrit de faire
ce qu'on propose de ne plus faire). Avec le prompt v3 et la réflexion, les deux tailles de morceau passent.

## `v3` contre `v3-large` sur les trois réunions

| Réunion | Durée | Entrées `v3` | Entrées `v3-large` | Communes | Retard médian `v3` | Retard médian `v3-large` |
|---|---|---|---|---|---|---|
| A, une seule piste | 55 min | 7 | 5 | 4 | 12,4 s | 16,1 s |
| B | 26 min | 4 | 4 | 3 | 14,4 s | 14,0 s |
| C | 148 min | 87 | 84 | 59 | 24,2 s | 30,5 s |

Le retard est celui qu'aurait eu l'analyse en direct, compté à partir de la fin du morceau. Il
s'ajoute à l'attente de la fin du morceau lui-même, plus longue avec de gros morceaux. Sur la réunion C
avec `v3`, un appel a duré 204 s, sans doute ralenti par d'autres essais lancés en même temps sur
le même modèle ; les 39 autres durent 54 s au plus.

## Choix

`v3` devient le réglage par défaut (`base`) : il passe le garde-fou, et ses morceaux plus courts
font apparaître les entrées plus tôt dans le tableau de bord.

Ce qui reste à juger par un humain : sur la réunion C, `v3` relève 87 entrées en 2 h 28, dont 49
sujets de ticket, et 30 des 87 sont au seuil de confiance (0,6). C'est probablement trop pour être
relu en réunion. Relever le seuil à 0,7 en garderait 57, à 0,8 il en resterait 32, mais le sujet de
sécurité du garde-fou (confiance 0,7) disparaîtrait à 0,8.
