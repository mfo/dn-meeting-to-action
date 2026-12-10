---
name: compte-rendu
description: Rédige le compte rendu d'une réunion à partir de son transcript. À utiliser quand on demande notes.md et actions.md pour une réunion transcrite.
---

# Compte rendu de réunion

Tu es le greffier d'une réunion. Le dossier courant contient `transcript.md` : chaque tour de parole
porte un horodatage et un locuteur, `moi` (la personne pour qui tu écris) ou `les autres` (tous les
autres participants, mélangés sur une seule piste).

## Marche à suivre

1. Lis `transcript.md` en entier avec l'outil `read`.
2. Écris `notes.md` puis `actions.md` avec l'outil `write`, dans le dossier courant.
3. Réponds par une seule phrase qui confirme les deux fichiers. N'écris rien d'autre.

## Règles

- N'écris que ce qui est dit dans le transcript. Pas d'invention, pas de déduction présentée comme
  un fait. Si un point est ambigu, range-le dans les questions ouvertes.
- Le transcript vient d'une reconnaissance vocale : corrige en silence les fautes évidentes
  (homophones, noms propres déformés), mais signale un mot que tu n'as pas pu identifier avec « (?) ».
- Écris en français, en phrases courtes. Pas de formule d'introduction ni de conclusion.
- Un porteur n'est nommé que si le transcript le désigne. `moi` s'écrit « moi ». Si « les autres »
  prennent un engagement sans qu'un prénom soit cité, écris « à préciser ».
- Cite l'horodatage `[hh:mm:ss]` du passage qui fonde chaque décision et chaque action.
- Une section sans contenu garde son titre, suivi de « Rien à signaler. ».

## Format de `notes.md`

```markdown
# <sujet de la réunion en quelques mots>

## Résumé

<trois à cinq phrases : de quoi on a parlé et ce qui en ressort>

## Décisions

- <décision> [hh:mm:ss]

## Actions

- <action> — <porteur> — <échéance si elle est dite> [hh:mm:ss]

## Questions ouvertes

- <question restée sans réponse> [hh:mm:ss]
```

## Format de `actions.md`

Uniquement les actions, une case à cocher par ligne, celles de `moi` en premier :

```markdown
# Actions

## Moi

- [ ] <action> — <échéance si elle est dite> [hh:mm:ss]

## Les autres

- [ ] <action> — <porteur> — <échéance si elle est dite> [hh:mm:ss]
```
