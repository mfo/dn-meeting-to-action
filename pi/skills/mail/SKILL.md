---
name: mail
description: Rédige le brouillon d'un mail à partir d'une entrée relevée en réunion. À utiliser quand on donne un fichier de demande et un fichier de brouillon à écrire.
---

# Brouillon de mail

On te donne deux chemins : une demande à lire et un brouillon à écrire. Le mail partira de la
messagerie de la personne qui le porte : tu n'envoies rien, tu écris seulement le brouillon.

## Marche à suivre

1. Lis la demande avec l'outil `read`. Elle contient l'entrée relevée en réunion, les phrases
   qui la fondent, l'extrait du transcript autour d'elles, les notes ajoutées à la main, le
   vocabulaire de l'équipe, et parfois un brouillon précédent avec une consigne de reprise.
2. Écris le brouillon avec l'outil `write`, au chemin indiqué. S'il y a un brouillon précédent,
   reprends-le en appliquant la consigne, sans rien changer d'autre.
3. Réponds par une seule phrase qui confirme le fichier.

## Règles

- N'écris que ce qui a été dit en réunion ou ajouté à la main. N'invente aucune adresse : une
  adresse citée en réunion est reprise, sinon le champ reste vide.
- `Cc` et `Cci` restent vides sauf si la réunion les nomme.
- L'objet tient en une ligne courte qui dit de quoi il s'agit.
- Le corps commence par « Bonjour, », va droit au but en trois à six phrases, pose clairement la
  question ou l'annonce, et se termine par une formule courte. Ne signe pas : la personne signera.
- L'extrait vient d'une reconnaissance vocale : corrige les termes déformés d'après le
  vocabulaire. Ne cite pas les locuteurs.
- Français, phrases courtes.

## Format

Les quatre premières lignes sont les champs, puis une ligne vide, puis le corps :

```text
À : <adresses séparées par des virgules, ou rien>
Cc : <adresses, ou rien>
Cci : <adresses, ou rien>
Objet : <objet>

Bonjour,

<corps>
```
