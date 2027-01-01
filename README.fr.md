# ereader-reencode

*[English version](README.md)*

Une skill Claude, et le script autonome qui va avec, qui réencode les livres
illustrés pour qu'une liseuse E Ink tourne les pages sans ramer. BD, mangas,
albums jeunesse, documentaires illustrés : les livres qui font réfléchir la
liseuse quatre secondes avant d'afficher quoi que ce soit.

## Ce qui est contre-intuitif

**Le goulot d'étranglement n'est pas la taille du fichier, c'est le coût de
décodage par page.** Les deux tirent en sens inverse, et se tromper là-dessus
annule tout le travail.

Un fichier source est léger sur le disque *parce qu'il reporte le travail sur
la liseuse*. Un scan d'Internet Archive fait tenir cinq mégapixels dans 17 Ko,
en JPEG 2000, décodé par transformée en ondelettes, avec un masque JBIG2
distinct à décoder et à composer par-dessus. La compression est spectaculaire.
L'addition se paie à chaque tourne de page, sur un appareil au processeur lent.

La sortie de cet outil est donc **souvent plus lourde sur le disque et trois à
dix fois moins coûteuse à afficher** : du JPEG baseline, dimensionné à la
dalle, un seul canal de gris quand le livre est réellement monochrome, aucun
masque.

D'où la seule chose à ne jamais faire : recompresser la sortie pour l'alléger.
Cela remet le problème en place.

## Trois sortes de livres, trois traitements

Le script tranche lui-même et affiche son verdict avant de convertir, parce que
les confondre casse des livres.

| Verdict | Ce que c'est | Ce qui lui arrive |
|---|---|---|
| `OK` | Un livre en pages-images : album, BD, manga | Reconstruit en EPUB à mise en page fixe, une image par page |
| `REFLOW` | Un EPUB redistribuable portant plusieurs images par document | Structure préservée, seules les images trop grandes sont réduites |
| `TEXTE` | Un roman, images sous la moitié du fichier | **Copié tel quel, jamais réencodé** |

Un roman transformé en images perd son texte, sa recherche, son dictionnaire et
le réglage de la taille des polices, et gagne cinquante fois son poids. Si
quelqu'un affirme que son roman rame, la cause est ailleurs : ce ne sont pas
les EPUB de texte qui font ramer une liseuse E Ink.

## Deux choses dont la dalle a besoin

- **Les mots en couleur.** Les documentaires illustrés impriment leurs mots-clés
  en blanc sur un aplat pastel ou en orange sur jaune pâle : ils ne ressortent
  que par la teinte, et une dalle Kaleido délave la teinte. Le convertisseur
  ajoute du contraste local sur la seule luminance, qui cerne les lettres
  claires et fonce les lettres colorées sans changer les couleurs
  (`--contrast 150` par défaut, `0` pour l'éteindre).
- **Les pages centrées.** Une page dont la forme diffère de celle de l'écran,
  comme un documentaire carré sur un écran 3:4, est cadrée aux proportions de
  l'écran, l'image au milieu, au lieu d'être calée en haut avec toute la bande
  vide en dessous.

## Utiliser le script seul

Il lui faut Pillow, plus PyMuPDF pour les PDF. Pas d'ImageMagick. poppler est
facultatif : s'il est installé, le contrôle décrit plus bas s'en sert pour
afficher le PDF source indépendamment du convertisseur.

```bash
pip install pillow pymupdf
python skills/ereader-reencode/scripts/reencode.py --list-devices
python skills/ereader-reencode/scripts/reencode.py "livre.pdf" --device era-color --out reencode
```

Avec les métadonnées, pour une bibliothèque lisible sur l'appareil :

```bash
python skills/ereader-reencode/scripts/reencode.py "livre.pdf" \
    --device inkpad-color-3 \
    --title "Mon ballon" --author "Mario Ramos"
```

## Chaque livre est comparé à sa source

Après chaque conversion, `reencode.py` lance `verify.py`, un script séparé qui
ne partage aucun code avec le convertisseur. Il compare la sortie à la source
page par page : nombre et ordre des pages, contenu, couleur, cadrage,
dimensions, type de JPEG, et le contraste local qui garde lisibles les mots en
couleur. Un roman doit ressortir identique. Chaque contrôle
correspond à un défaut réellement survenu, comme un album réduit à 4 pages
sur 43.

Si un livre échoue, la commande le dit et sort avec le code 1. Le contrôle ne
se désactive pas.

```bash
# écrire aussi une planche de contrôle, source en haut et sortie en bas
python skills/ereader-reencode/scripts/reencode.py "livre.pdf" --device era-color --sheet qa
# contrôler un livre converti plus tôt
python skills/ereader-reencode/scripts/verify.py "livre.pdf" "reencoded/livre.epub" --device era-color
# après la copie sur la liseuse, comparer les deux dossiers
python skills/ereader-reencode/scripts/verify.py --copied "/bibliotheque/dossier" "/Volumes/LISEUSE/dossier"
```

Il prouve le fichier, pas le rendu sur l'appareil.

## Profils d'appareils

Trois sont intégrés : PocketBook Era Color, Vivlio et PocketBook InkPad Color
3, et le PocketBook Era monochrome. N'importe quelle autre dalle passe par
`--width` et `--height`.

Les profils portent la **résolution native noir et blanc** de la dalle, et
[`references/devices.md`](skills/ereader-reencode/references/devices.md)
explique pourquoi ce chiffre plutôt que celui de la couleur, et quel bug précis
naît de l'erreur. Une page mise en page en 1264 × 1430 a déjà affiché un quart
d'elle-même, parce que la liseuse travaillait contre la surface couleur, à
moitié résolution.

## L'installer comme skill

```bash
cp -R skills/ereader-reencode ~/.claude/skills/
```

Demandez ensuite à Claude de réencoder un livre, ou dites simplement qu'un
livre rame sur votre liseuse, il déduira le reste.

## Ce qu'il ne sait pas faire

Rattraper un mauvais scan. Les pages de travers, les pages manquantes et le
texte illisible restent exactement ce qu'ils étaient.

## Licence

[CC BY 4.0](LICENSE). Réutilisez, adaptez, vendez ce que vous en tirez. Gardez
le crédit visible, comme l'explique [`NOTICE`](NOTICE).
