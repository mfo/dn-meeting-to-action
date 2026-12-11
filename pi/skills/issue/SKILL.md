---
name: issue
description: Rédige le brouillon d'une issue GitHub à partir d'une entrée validée en réunion. À utiliser quand on donne un fichier de demande et un fichier de brouillon à écrire.
---

# Brouillon d'issue

On te donne deux chemins : une demande à lire et un brouillon à écrire.

## Marche à suivre

1. Lis la demande avec l'outil `read`. Elle contient l'entrée validée en réunion, les phrases
   qui la fondent, l'extrait du transcript autour d'elles, les notes et liens ajoutés à la main,
   le vocabulaire de l'équipe, et parfois un brouillon précédent avec une consigne de reprise.
2. Écris le brouillon avec l'outil `write`, au chemin indiqué. S'il y a un brouillon précédent,
   reprends-le en appliquant la consigne, sans rien changer d'autre.
3. Réponds par une seule phrase qui confirme le fichier.

## Règles

- Reprends les notes et les liens ajoutés à la main : un lien va sous « Contexte ».
- N'écris que ce qui a été dit en réunion ou ajouté à la main. Ce qui manque pour traiter le sujet va sous
  « À préciser », jamais dans le corps comme un fait.
- L'extrait vient d'une reconnaissance vocale : corrige les termes déformés d'après le
  vocabulaire. Ne cite personne par son nom.
- Français, phrases courtes, pas d'introduction ni de conclusion.
- La première ligne est le titre, précédé de `# ` : une phrase courte qui nomme le changement.

## Format

```markdown
# <titre>

## Contexte

<ce qui a été dit, en deux ou trois phrases> [hh:mm:ss]

## Ce qu'il faut faire

- <changement attendu>

## À préciser

- <information absente de la réunion>
```
