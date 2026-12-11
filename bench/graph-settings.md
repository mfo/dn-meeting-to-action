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

## Choix du 10 décembre

`v3` est devenu le réglage par défaut : il passait le garde-fou, et ses morceaux plus courts
faisaient apparaître les entrées plus tôt. Mais sur la réunion C il relevait 87 entrées en 2 h 28,
dont 49 sujets de ticket, et son prompt reprenait des formules de la réunion du garde-fou.

Ces sept réglages et leurs prompts ont été retirés du dépôt le 11 décembre (l'historique les
garde) : le graphe ne lit plus leur format de sortie.

## 11 décembre : chapitres et entrées vivantes (`analyse-v4`)

L'analyse ne rend plus des entrées mais des opérations sur les entrées du chapitre en cours
(créer, préciser, fermer, fusionner, retirer), et détecte les changements de sujet. Le prompt v4
ne contient plus aucune formule tirée d'une réunion réelle. Même modèle, réflexion activée,
morceaux de 8 tours ou 3 500 caractères.

| Réunion | Durée | Entrées `v3` | Entrées ouvertes `v4` | Chapitres | Précisions | Questions fermées | Retirées | Citations retrouvées | Analyse médiane |
|---|---|---|---|---|---|---|---|---|---|
| A, une seule piste | 55 min | 7 | 6 | 2 | 0 | 0 | 0 | 6 sur 6 | 27,0 s |
| B | 26 min | 4 | 4 | 2 | 0 | 0 | 0 | 4 sur 4 | 25,7 s |
| C | 148 min | 87 | 52 | 4 | 10 | 4 | 1 | 70 sur 71 | 41,0 s |

Sur la réunion C : 57 entrées créées, dont 52 encore ouvertes à la fin (13 décisions, 5 actions,
11 questions, 23 sujets de ticket). Aucune fusion demandée par le modèle, et aucun doublon probable
(deux entrées ouvertes d'un même chapitre dont les textes se ressemblent à plus de 60 %). Les deux
attendus du garde-fou sont toujours retrouvés sur la réunion A.

Ce qui a été vérifié en lisant le rejeu de la réunion C : les dix précisions portent bien sur
l'entrée du même sujet, relevée quelques minutes plus tôt ; les quatre questions fermées le sont
par la réponse donnée dans la discussion ; l'entrée retirée est une proposition que le groupe
abandonne. Le dernier chapitre dure 76 minutes et porte 24 entrées sans que le rattachement se
dégrade de façon visible.

Ce qui reste à juger par un humain :

- 52 entrées pour 2 h 28, c'est encore une toutes les trois minutes, et 23 sujets de ticket.
- Les textes d'entrée sont longs, souvent plus de 150 caractères, malgré la consigne.
- L'analyse d'un morceau est plus lente qu'avec `v3` : 26 à 41 s en médiane, 89 s au plus sur la
  réunion C. Une partie de ce rejeu a tourné pendant que d'autres essais occupaient le modèle ;
  la mesure est à refaire seule.
- La mesure des doublons est une heuristique sur la ressemblance des textes : elle ne voit pas
  deux entrées qui diraient la même chose avec des mots différents.

## Mot d'appel

`bench/wake_word.py` fait dire 48 ordres par quatre voix de synthèse de macOS et les transcrit avec
le modèle de la réunion. « OK greffier » est d'abord reconnu 44 fois sur 48 : une des voix voit son
« OK » de début de phrase transcrit « et » ou « pied ». Après avoir accepté n'importe quel mot court
devant « greffier », sauf un déterminant, il est reconnu 48 fois sur 48. Ce sont des voix de
synthèse sans bruit : une vraie voix dans une vraie pièce fera moins bien, et la tolérance ajoutée
peut déclencher un ordre sur une phrase comme « et greffier ».

À travers le périphérique de bouclage du test de bout en bout, le résultat est nettement moins
bon. Un ordre court dit après un silence ressort méconnaissable (« Ok, je vais fouiller »). Le
même ordre précédé de quelques mots passe, mais « greffier » y est transcrit tantôt « Greffier »,
tantôt « Griffin ». Abaisser le seuil de ressemblance du mot long à 60 % acceptait « Griffin », mais
prenait aussi « je préfère » pour le mot d'appel dans la même réunion : le seuil est resté à 75 %,
et les pronoms ne sont plus pris pour un « OK » mal entendu. Mieux vaut un ordre manqué, qu'on
répète, qu'un ordre déclenché par une phrase ordinaire. Ce bouclage (le périphérique audio de Teams) traite
probablement le son ; rien ne dit qu'un vrai micro se comporte de la même façon, dans un sens ou
dans l'autre. Le mot d'appel est donc à éprouver à la voix avant de s'y fier, et à changer par
`MEETING_WAKE_WORD` s'il est mal reconnu.

Le mot d'appel par défaut est donc devenu « OK ordinateur ». Comparaison à travers le même bouclage,
six phrases par candidat (deux voix, avec et sans amorce) :

| Mot d'appel | Reconnu |
|---|---|
| OK ordinateur | 6 sur 6 |
| OK robot | 6 sur 6 |
| OK greffier | 5 sur 6 |
| OK assistant | 5 sur 6 |
| Dis assistant | 5 sur 6 |

Six phrases par candidat ne départagent pas grand-chose ; « ordinateur » a été préféré à « robot »
parce qu'un mot long laisse plus de marge à la transcription.

## 11 décembre : retraitement depuis le son

La réunion d'entraînement (40 minutes, une seule voix, importée d'un fichier audio) retraitée
depuis son son : 126 tours, 16 morceaux, 2 chapitres, aucune entrée, comme attendu sur une
chronique. Analyse d'un morceau : 23 s en médiane, 37 s au plus. Vitesse d'écoute soutenable : ×7,
le rapport entre la durée de la réunion et le temps passé par le modèle. Le tout, transcription
comprise, a pris un peu plus de six minutes.

La réunion synthétique du test de bout en bout (trois minutes, deux pistes), retraitée depuis son
son, redonne exactement les 25 tours du direct.

## 11 décembre : le délai réel entre une phrase et son entrée

Le journal permet de mesurer ce que les rejeux précédents ne mesuraient pas : le temps entre la
phrase qui fonde une entrée et le moment où l'entrée apparaît. Ce n'est pas le temps d'analyse
d'un morceau (20 à 40 s) : s'y ajoute l'attente que le morceau se ferme.

| Réunion | Morceaux | Entrées | Délai médian | Délai maximal | Vitesse d'écoute soutenable |
|---|---|---|---|---|---|
| B, 26 min | 9 | 6 | 118 s | 183 s | ×13 |
| A, 55 min, une seule piste | 21 | 8 | 102 s | 151 s | ×12 |

Ces deux journaux sont reconstruits depuis le transcript : les heures des phrases y sont estimées,
donc ces délais sont des ordres de grandeur, pas des mesures. Une première version du
retraitement n'appliquait pas la règle du direct qui ferme un morceau après une minute de silence :
les délais y étaient de 129 s et 418 s en médiane, jusqu'à 16 minutes au pire sur la réunion A.

Ce qu'il faut en retenir : en direct, une entrée arrive environ deux minutes après la phrase.
C'est la fermeture du morceau qui coûte, pas le modèle. Des morceaux plus courts raccourciraient
ce délai au prix de plus d'appels et de moins de contexte par appel ; ce n'est pas essayé.
