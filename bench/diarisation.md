# Diarisation : quel modèle

Mesuré le 12/12/2026 avec `bench/diarisation.py`, sur un Mac M-series, chaque piste diarisée à part.

## Réunion de test (vérité connue)

La réunion de `tests/e2e` : 234 s, 28 prises de parole, trois voix de synthèse (deux sur la sortie
son, une au micro). Chaque prise de parole est rattachée à la ligne du dialogue qu'elle dit, qui
nomme son locuteur ; les 28 l'ont été. La pureté est la part des prises de parole attribuées au bon
locuteur, avec la meilleure correspondance entre groupes trouvés et personnes.

| Modèle (MLX, `mlx-audio`) | Locuteurs trouvés | Prises sans locuteur | Pureté | Calcul | Poids |
|---|---|---|---|---|---|
| Sortformer v2.1, en flux (`diar_streaming_sortformer_4spk-v2.1-fp16`) | 3 | 0 | **100 %** | 18 ms par seconde de son | 236 Mo |
| Sortformer v1, d'un bloc (`diar_sortformer_4spk-v1-fp16`) | 3 | 4 | 71 % | 1 ms par seconde de son | 247 Mo |
| Nemotron 3 (`Nemotron-3-Diarization`) | 2 | 0 | 71 % | 8 ms par seconde de son | 199 Mo |

## Une vraie réunion (pas de vérité, chiffres seulement)

Un daily de 42 minutes, 326 prises de parole.

| Modèle | Locuteurs trouvés | Prises sans locuteur | Calcul |
|---|---|---|---|
| Sortformer v2.1, en flux | 6 | 68 (21 %) | 8 ms par seconde de son |
| Nemotron 3 | 9 | 46 (14 %) | 2 ms par seconde de son |

Sans vérité, ces nombres ne disent pas lequel a raison. Une prise « sans locuteur » est une parole
que le modèle n'a attribuée à personne au seuil de 0,5 : souvent une prise très courte, ou de la
parole sous le seuil.

Mémoire du processus pendant la mesure : 1,1 Go sur la réunion de test, 1,6 Go sur le daily.

## Choix : Sortformer v2.1 en flux

- **C'est le seul juste sur la vérité connue** : 100 % contre 71 %.
- **Il est fait pour le direct** : il traite le son par morceaux de 5 s et garde la cohérence des
  locuteurs d'un morceau à l'autre, grâce à un cache qui ne vit qu'en mémoire.
- **Il ne fabrique pas d'empreinte à stocker** : il rend directement « qui parle quand », sans
  vecteur de voix à garder entre deux réunions.
- **Il est déjà dans `mlx-audio`**, qui fait la transcription : pas de PyTorch à ajouter. Le seul
  accès réseau est le téléchargement des poids, une fois.
- **Coût** : 18 ms de calcul par seconde de son sur la réunion de test, 8 ms sur le daily, soit
  moins de 2 % du temps réel.

Ses limites : au plus quatre locuteurs par piste ; au-delà, des voix se confondent. Une prise
qu'il n'attribue à personne garde le locuteur de sa piste, avec une confiance basse.

## Ce qui n'a pas été essayé

- **Empreintes de voix puis regroupement** (SpeechBrain ECAPA, WeSpeaker) : il faut PyTorch, ou un
  modèle ONNX et ses propres calculs de spectre, et surtout une empreinte par prise de parole, que
  l'on doit ensuite s'interdire de garder. Avec 100 % pour Sortformer, ce n'était pas nécessaire.
- **pyannote** : PyTorch, et des poids dont le téléchargement demande un compte Hugging Face et
  l'acceptation de conditions. Pas essayé pour cette raison.
