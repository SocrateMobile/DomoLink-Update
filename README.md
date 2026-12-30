# 🚀 DomoLink Update (HACS / Marketplace Force Refresh)

Intégration Home Assistant dédiée à l'**analyse et à l'actualisation forcée** de l'ensemble de vos intégrations, cartes et thèmes **HACS / Marketplace**, afin de faire apparaître immédiatement les nouvelles mises à jour sans attendre le cycle de rafraîchissement interne (souvent plusieurs heures).

## ✨ Fonctionnalités

- **Détection automatique multi-store** : prend en charge **HACS** (`hass.data["hacs"]`), **Marketplace** (`hass.data["marketplace"]`) et les entités natives `update.*`.
- **Actualisation forcée en parallèle** : appelle `update_repository(ignore_issues=True, force=True)` sur chaque dépôt installé (concurrence configurable de 1 à 10 pour préserver le quota GitHub), rafraîchit immédiatement les entités `update.*` via `homeassistant.update_entity` et sauvegarde les métadonnées du store.
- **Vérification directe GitHub (optionnelle)** : interroge `releases/latest` (en réutilisant le jeton HACS en mémoire ou un PAT optionnel) et affiche le quota API GitHub restant.
- **Panneau latéral dédié (`Mises à jour HACS`)** :
  - Thème adaptatif **🌓 Auto / ☀️ Clair / 🌙 Sombre** ;
  - Bouton **⚡ Forcer l'actualisation de tous les dépôts** ou **🔄 Forcer** sur un dépôt précis ;
  - Badge **🔥 MAJ** animé + bouton **⬆️ Installer** en un clic (`update.install`) ;
  - Filtres rapides (Tous, Mises à jour, Intégrations, Frontend/Cartes, À jour) et recherche instantanée.
- **Entités & Services natifs Home Assistant** :
  - `button.domolink_update_forcer_actualisation_hacs_marketplace`
  - `sensor.domolink_update_mises_a_jour_disponibles`
  - `sensor.domolink_update_depots_installes`
  - `sensor.domolink_update_derniere_analyse_forcee`
  - `binary_sensor.domolink_update_mises_a_jour_en_attente`
  - Services `domolink_update.force_refresh` et `domolink_update.install_update` (utilisables dans vos automatisations).

## 📦 Installation via HACS / Marketplace

1. Ouvrez **HACS** (ou **Marketplace**) → menu `⋮` → **Dépôts personnalisés**.
2. Ajoutez l'URL : `https://github.com/SocrateMobile/DomoLink-Update` (catégorie **Intégration**).
3. Installez **DomoLink Update** et redémarrez Home Assistant.
4. Allez dans **Paramètres → Appareils et services → Ajouter une intégration → DomoLink Update**.
