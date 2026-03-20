# RGPD/GDPR Compliance Setup for Odoo 19 SaaS

> Script Python pour configurer automatiquement la conformité RGPD sur une instance Odoo Online (SaaS) via XML-RPC.
> Aucune dépendance externe requise. Compatible Odoo 19 SaaS et Odoo.sh.

**Auteur** : Softeam
**Version** : 1.0
**Licence** : MIT
**Testé sur** : Odoo 19 SaaS (saas-19.2), Odoo 19 Enterprise (Odoo.sh)

---

## Le problème

La CNIL exige 3 choses pour le marketing digital :

1. **Consentement spécifique par finalité** — Newsletter, Promotions, Événements ne sont pas la même chose
2. **Preuve traçable** — Date, source, action positive (checkbox)
3. **Revalidation périodique** — Redemander le consentement si pas d'interaction depuis 18 mois

Odoo natif ne couvre que partiellement ces exigences. Ce script comble le gap.

---

## Ce que le script crée

| # | Élément | Détail |
|---|---------|--------|
| 1 | **Mailing Lists** | 4 listes (Newsletter, Promotions & Offres, Événements, Catalogue produits) |
| 2 | **Champs RGPD** | 17 champs `x_rgpd_*` sur `res.partner` (consentement/date/source par canal + interaction + IP + revalidation + notes) |
| 3 | **Onglet RGPD** | Vue héritée sur la fiche contact avec consentements par canal |
| 4 | **Filtres de recherche** | 5 favoris partagés (Newsletter OK, Promos OK, Événements OK, Revalidation requise, Aucun consentement) |
| 5 | **Actions automatisées** | Log consentement à l'inscription + log désinscription mailing list |
| 6 | **Crons** | Revalidation hebdomadaire (18 mois), auto-révocation (30j grâce), MAJ interactions quotidienne |
| 7 | **Actions de masse** | 5 actions sur les contacts (consentement tous/newsletter/promos, révocation, revalidation OK) |
| 8 | **Marketing Automation** | Campagne brouillon pour revalidation email |
| 9 | **Page web** | `/preferences` — page de gestion des consentements marketing |

---

## Prérequis

- Python 3.8+
- Un compte Odoo avec les droits **Administration / Settings**
- Modules Odoo installés (optionnels mais recommandés) :
  - **Email Marketing** — pour les mailing lists et les actions automatisées
  - **Marketing Automation** — pour la campagne de revalidation
  - **Website** — pour la page `/preferences`

Le script détecte automatiquement les modules installés et saute les étapes non applicables.

---

## Installation

```bash
# Cloner ou télécharger le script
curl -O https://raw.githubusercontent.com/softeamg/odoo-rgpd-setup/main/setup_rgpd_saas.py

# Ou copier le fichier setup_rgpd_saas.py dans votre répertoire
```

---

## Utilisation

```bash
python3 setup_rgpd_saas.py \
  --url https://votre-instance.odoo.com \
  --db votre-base \
  --login admin@exemple.com \
  --password votre_mot_de_passe
```

### Paramètres

| Paramètre | Description | Exemple |
|-----------|-------------|---------|
| `--url` | URL de l'instance Odoo | `https://ma-boite.odoo.com` |
| `--db` | Nom de la base de données | `ma-boite` |
| `--login` | Login utilisateur | `admin@ma-boite.com` |
| `--password` | Mot de passe | `monpassword` |

### Trouver le nom de la base

- **Odoo Online** : c'est le sous-domaine (ex: `ma-boite` pour `ma-boite.odoo.com`)
- **Odoo.sh** : visible dans le panneau Odoo.sh, onglet Databases

---

## Détail des éléments créés

### Champs sur `res.partner` (17 champs)

**Par canal** (Newsletter, Promotions, Événements, Catalogue) :

| Champ | Type | Description |
|-------|------|-------------|
| `x_rgpd_{canal}_consent` | Boolean | Consentement actif |
| `x_rgpd_{canal}_date` | Date | Date du consentement |
| `x_rgpd_{canal}_source` | Char | Source (Formulaire web, Import CRM, Saisie manuelle, Double opt-in) |

**Champs globaux** :

| Champ | Type | Description |
|-------|------|-------------|
| `x_rgpd_last_interaction` | Date | Dernière interaction marketing (ouverture, clic, échange) |
| `x_rgpd_consent_ip` | Char | Adresse IP au moment du consentement |
| `x_rgpd_revalidation_due` | Boolean | Revalidation requise (auto-calculé) |
| `x_rgpd_revalidation_date` | Date | Date à laquelle la revalidation a été déclenchée |
| `x_rgpd_consent_notes` | Text | Historique et notes (rempli automatiquement) |

### Actions de masse (menu Action sur les contacts)

- **Enregistrer consentement (tous canaux)** — Coche tous les consentements avec la date du jour
- **Révoquer tous les consentements** — Décoche tout + log dans les notes
- **Marquer revalidation effectuée** — Réinitialise le flag revalidation
- **Enregistrer consentement Newsletter uniquement**
- **Enregistrer consentement Promotions uniquement**

### Crons automatiques

| Cron | Fréquence | Action |
|------|-----------|--------|
| Vérification revalidation | Hebdomadaire | Flagge les contacts sans interaction depuis 18 mois |
| Auto-révocation | Hebdomadaire | Révoque les consentements 30 jours après le flag revalidation sans réponse |
| MAJ interactions | Quotidien | Met à jour `x_rgpd_last_interaction` depuis les traces email (ouvertures, clics) |

### Flux de revalidation

```
Contact inscrit (consentement = True)
    │
    ├── Interaction régulière (ouverture, clic, échange)
    │   └── x_rgpd_last_interaction mis à jour → pas de revalidation
    │
    └── Aucune interaction depuis 18 mois
        └── Cron hebdo → x_rgpd_revalidation_due = True
            │
            ├── Le contact reconfirme → revalidation OK
            │
            └── Pas de réponse sous 30 jours
                └── Cron hebdo → révocation automatique de tous les consentements
                    + opt-out de toutes les mailing lists
                    + log dans x_rgpd_consent_notes
```

---

## Étape manuelle après le script

Le script crée tout automatiquement sauf **une seule étape** :

### Configurer le template email de revalidation

1. Aller dans **Marketing > Marketing Automation**
2. Ouvrir la campagne **"RGPD: Revalidation consentement"**
3. Ajouter une activité **"Envoyer un email"**
4. Créer le template avec un texte du type :

> Bonjour {nom},
>
> Vous êtes inscrit(e) à nos communications marketing depuis le {date}.
> Nous n'avons pas eu d'interaction avec vous récemment.
>
> Souhaitez-vous continuer à recevoir nos emails ?
>
> [Oui, je reste inscrit(e)] — lien vers /preferences
> [Non, me désinscrire] — lien de désinscription
>
> Conformément au RGPD, sans réponse de votre part sous 30 jours,
> nous vous désinscrirons automatiquement.

5. Démarrer la campagne

### Créer l'onglet RGPD via Studio (si la vue automatique échoue)

1. Aller dans **Paramètres > Studio**
2. Ouvrir le formulaire **Contact**
3. Ajouter un **nouvel onglet** nommé "RGPD"
4. Glisser-déposer les champs `x_rgpd_*` dans l'onglet
5. Organiser en 2 colonnes : gauche = consentements, droite = conformité

---

## Idempotent et résilient

- Le script peut être **relancé plusieurs fois** sans créer de doublons
- Il détecte automatiquement les **modules non installés** et saute les étapes
- Il fonctionne sur les **bases trial** (certaines fonctionnalités limitées) et les **bases de production**

---

## Compatibilité

| Environnement | Champs | Listes | Vue | Filtres | Automations | Crons | Actions masse | Page web |
|---------------|--------|--------|-----|---------|-------------|-------|---------------|----------|
| **Odoo.sh 19** | OK | OK | OK | OK | OK | OK | OK | OK |
| **Odoo SaaS 19** (prod) | OK | OK | OK | OK | OK | OK | OK | OK |
| **Odoo SaaS 19** (trial) | OK | OK | Limité* | Limité* | Limité* | Limité* | OK | OK |

*Les bases trial ont des restrictions XML-RPC sur certains modèles techniques. Utiliser Studio pour l'onglet RGPD.

---

## Conformité CNIL — Couverture

| Exigence CNIL | Couvert ? | Comment |
|---------------|-----------|---------|
| Consentement spécifique par finalité | Oui | 4 canaux distincts avec mailing lists séparées |
| Date de consentement | Oui | Champ `x_rgpd_{canal}_date` |
| Source du consentement | Oui | Champ `x_rgpd_{canal}_source` |
| Preuve du texte présenté | Partiel | Non stocké nativement — documenter dans les notes |
| Adresse IP | Partiel | Champ disponible, remplissage à configurer côté formulaire web |
| Revalidation périodique | Oui | Cron automatique 18 mois + révocation 30 jours |
| Droit de désinscription | Oui | Actions masse + lien désinscription emails + page /preferences |
| Historique des consentements | Oui | Champ notes auto-alimenté + dates par canal |
| Droit d'accès/rectification/suppression | Partiel | Standard Odoo (export contacts, RGPD settings) |

**Couverture estimée : ~80% des exigences CNIL** pour le marketing digital.

---

## Personnalisation

### Modifier les canaux de consentement

Éditer la constante `CONSENT_CHANNELS` dans le script :

```python
CONSENT_CHANNELS = [
    ('newsletter', 'Newsletter'),
    ('promotions', 'Promotions'),
    ('events', 'Événements'),
    ('catalogue', 'Catalogue'),
    # Ajouter vos canaux ici :
    ('sms', 'SMS Marketing'),
    ('phone', 'Appels téléphoniques'),
]
```

### Modifier la durée de revalidation

```python
REVALIDATION_MONTHS = 18        # Durée avant revalidation (CNIL recommande 36 mois max)
REVALIDATION_GRACE_DAYS = 30    # Délai de grâce après notification
```

### Modifier les mailing lists

```python
MAILING_LISTS = [
    {'name': 'Newsletter', 'is_public': True},
    {'name': 'Promotions & Offres', 'is_public': True},
    # Ajouter vos listes ici
]
```

---

## FAQ

**Q: Le script modifie-t-il des données existantes ?**
A: Non. Il crée uniquement de nouveaux éléments (champs, vues, actions). Aucune donnée existante n'est modifiée.

**Q: Puis-je le désinstaller ?**
A: Les champs `x_rgpd_*` peuvent être supprimés via Studio ou en supprimant les enregistrements `ir.model.fields`. Les vues, actions et crons peuvent être désactivés/supprimés via l'interface Odoo en mode debug.

**Q: Ça marche avec Odoo Community ?**
A: Partiellement. Les champs et actions de masse fonctionnent. Les mailing lists, Marketing Automation et Website nécessitent les modules Enterprise.

**Q: Est-ce suffisant pour être 100% conforme CNIL ?**
A: Non. La conformité CNIL complète nécessite aussi : politique de confidentialité, DPO désigné, registre des traitements, PIA si données sensibles, etc. Ce script couvre la partie **consentement marketing**.

---

## Contribuer

Issues et PRs bienvenues sur le dépôt GitHub.

## Licence

MIT — Libre d'utilisation, modification et distribution.
