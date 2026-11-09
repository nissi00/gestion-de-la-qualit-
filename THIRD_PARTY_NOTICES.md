# Composants de la rubrique Conception

Tech Process intègre l'éditeur **web open source** draw.io ; il ne redistribue ni draw.io Desktop ni l'image docker-drawio. Aucun abonnement ni clé de licence commerciale n'est nécessaire pour les composants retenus dans cette application interne.

## Version et modifications

- Source : https://github.com/jgraph/drawio
- Version annoncée par l'amont : 32.6.10 ; commit `c72c9a98b7a6ce392556ed04c05e0ff19f43f5c3`.
- Archive et empreinte SHA-256 : `drawio.lock.json`. Le téléchargement n'intervient que lors de la construction, jamais pendant l'utilisation du logiciel.
- Licence du code : Apache-2.0. Les mentions de copyright, licences et en-têtes amont sont conservés.
- Fichiers modifiés : `editor/index.html` (CSP), `editor/js/PreConfig.js` et `editor/js/PostConfig.js` (configuration interne, services désactivés, accès à l'instance de l'éditeur dans son iframe). Ces modifications sont signalées dans les fichiers. Le script reproductible est `scripts/prepare_drawio.py`.
- Les icônes, formes et modèles ont des conditions spécifiques, reproduites intégralement dans les fichiers `*-LICENSE.txt` et le README amont. Leur utilisation comme ressources dans l'écosystème Atlassian est restreinte ; Tech Process n'est pas une intégration Atlassian. Certaines marques et icônes appartiennent à leurs titulaires. Aucun droit sur ces marques n'est transféré.
- draw.io est une marque de ses titulaires ; aucune affiliation ni certification de Tech Process n'est revendiquée. Le README amont propose aussi une édition de production payante : cette intégration utilise le code Apache-2.0, sans inclure ce support commercial.

## Bibliothèques JavaScript

Les versions suivantes proviennent du manifeste de dépendances du commit épinglé. Les textes correspondants sont dans `third_party` et les mentions figurant dans les ressources distribuées sont conservées.

| Composant | Version | Licence retenue |
|---|---|---|
| mxGraph et code draw.io | commit ci-dessus | Apache-2.0 |
| JSZip | 3.10.1 | MIT, option retenue parmi les licences proposées |
| perfect-freehand | 1.2.3 | MIT |
| jQuery | 3.6.0 | MIT |
| pako | 2.2.0 | MIT et Zlib |
| crypto-js | 4.2.0 | MIT |
| DOMPurify | 3.4.17 | Apache-2.0, option retenue |
| spin.js | 2.0.0 | MIT |
| roughjs | 4.6.6 | MIT |
| MathJax | 4.1.3 | Apache-2.0 |
| libavoid (routage, bundle JS amont) | bundle du commit draw.io | LGPL-2.1 ; texte amont et README conservés |

Les bundles auxiliaires livrés par l'amont (notamment mise en page et importateurs) restent accompagnés de leurs en-têtes et mentions. Les formes restent dans leurs bibliothèques locales. Les fonctions qui nécessitent un service distant sont indisponibles ; leur présence éventuelle dans le code amont ne leur donne aucun accès au réseau.

## PySide6 / Qt / Chromium

PySide6, Shiboken et les modules Qt utilisés (dont Qt WebEngine et Qt WebChannel) : **6.10.1**, option **LGPL-3.0** de la distribution open source. Chromium et ses dépendances comportent plusieurs licences libres ; leurs textes complets sont consultables hors ligne via **Modélisation → Licences → Crédits Chromium (locaux)**. Les licences LGPL-3.0, GPL-3.0 (texte incorporé par référence dans LGPL-3.0), BSD et les mentions tierces sont conservées dans le paquet.

Les bibliothèques Qt/PySide restent des fichiers séparés sous `_internal`, chargés dynamiquement par l'application. Il est permis de les remplacer par des versions compatibles et d'effectuer l'ingénierie inverse nécessaire au débogage de telles modifications, conformément à la LGPL. Aucun mécanisme de signature n'interdit ce remplacement dans une installation de développement. Le lanceur vérifie les paquets officiels : tester une bibliothèque modifiée dans une copie de développement lancée directement, hors du cache entretenu par le lanceur.

Sources et reconstruction des bibliothèques, non modifiées par Tech Process :

- Qt : https://download.qt.io/official_releases/qt/6.10/6.10.1/submodules/ et https://code.qt.io/cgit/qt/ (tags v6.10.1, notamment qtbase, qtdeclarative, qtwebchannel et qtwebengine ; ce dernier inclut son Chromium tiers).
- PySide / Shiboken : https://code.qt.io/cgit/pyside/pyside-setup.git/ (tag v6.10.1).
- libavoid : https://github.com/mjwybrow/adaptagrams ; bundle et adaptateur distribués sans modification dans l'archive draw.io épinglée. Le README amont décrit le bundle JavaScript et sa construction.
- Construction de Tech Process : sources Python du dépôt, `requirements-build.txt`, `scripts/build_release.py` et workflow de publication. Aucun code de licence commerciale Qt n'est utilisé.

Cette livraison vise l'usage dans une même entreprise. Pour une redistribution à une autre entité, conserver les textes, les sources correspondantes et les modalités de remplacement exigés par les licences applicables ; les liens vers les projets amont ne constituent pas à eux seuls une offre écrite de sources. Les fichiers originaux de licence font foi.

Les adresses et empreintes des textes supplémentaires téléchargés sont dans `third_party/provenance.json`. Les textes draw.io sont extraits de l'archive épinglée et vérifiée. Le texte MIT de spin.js est repris du dépôt officiel actuel, qui conserve l'attribution à Felix Gnass ; le bundle 2.0.0 livré par draw.io reste inchangé.
