#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Setup RGPD/GDPR compliance on Odoo Online (SaaS) via XML-RPC.
100% automatisé — crée tout : listes, champs, vues Studio, actions, crons, filtres.

Usage:
    python3 setup_rgpd_saas.py --url https://mydb.odoo.com --db mydb --login admin --password admin

Requirements: Python 3.8+, no external dependencies.
"""

import argparse
import sys
import xmlrpc.client


# ============================================================================
# CONFIG
# ============================================================================

MAILING_LISTS = [
    {'name': 'Newsletter', 'is_public': True},
    {'name': 'Promotions & Offres', 'is_public': True},
    {'name': 'Événements', 'is_public': True},
    {'name': 'Catalogue produits', 'is_public': True},
]

CONSENT_CHANNELS = [
    ('newsletter', 'Newsletter'),
    ('promotions', 'Promotions'),
    ('events', 'Événements'),
    ('catalogue', 'Catalogue'),
]

REVALIDATION_MONTHS = 18
REVALIDATION_GRACE_DAYS = 30


# ============================================================================
# RPC HELPER
# ============================================================================

class OdooRPC:
    def __init__(self, url, db, login, password):
        self.url = url.rstrip('/')
        self.db = db
        self.pwd = password
        self.uid = xmlrpc.client.ServerProxy(
            f'{self.url}/xmlrpc/2/common'
        ).authenticate(db, login, password, {})
        if not self.uid:
            raise Exception("Authentication failed")
        self.m = xmlrpc.client.ServerProxy(f'{self.url}/xmlrpc/2/object')
        print(f"Connected to {url} as {login} (uid={self.uid})")

    def search(self, model, domain, **kw):
        return self.m.execute_kw(self.db, self.uid, self.pwd, model, 'search', [domain], kw)

    def search_read(self, model, domain, fields, **kw):
        return self.m.execute_kw(self.db, self.uid, self.pwd, model, 'search_read', [domain], {'fields': fields, **kw})

    def create(self, model, vals):
        return self.m.execute_kw(self.db, self.uid, self.pwd, model, 'create', [vals])

    def write(self, model, ids, vals):
        return self.m.execute_kw(self.db, self.uid, self.pwd, model, 'write', [ids, vals])

    def fields_get(self, model):
        return self.m.execute_kw(self.db, self.uid, self.pwd, model, 'fields_get', [], {'attributes': ['string', 'type']})

    def model_id(self, name):
        ids = self.search('ir.model', [('model', '=', name)])
        return ids[0] if ids else None

    def field_exists(self, model, field_name):
        return field_name in self.fields_get(model)

    def model_exists(self, model_name):
        try:
            self.m.execute_kw(self.db, self.uid, self.pwd, model_name, 'search', [[]], {'limit': 0})
            return True
        except Exception:
            return False

    def safe_create(self, model, vals, check_field='name', label=None):
        name = vals.get(check_field, label or '')
        existing = self.search(model, [(check_field, '=', name)])
        if existing:
            print(f"  [exists] {name}")
            return existing[0]
        try:
            rid = self.create(model, vals)
            print(f"  [created] {name} (id={rid})")
            return rid
        except Exception as e:
            print(f"  [error] {name}: {str(e)[:200]}")
            return None


# ============================================================================
# 1. MAILING LISTS
# ============================================================================

def setup_mailing_lists(rpc):
    print("\n" + "=" * 60)
    print("  1. MAILING LISTS (1 par finalité RGPD)")
    print("=" * 60)
    if not rpc.model_exists('mailing.list'):
        print("  [skip] Email Marketing non installé — listes non créées")
        return []
    ids = []
    for ml in MAILING_LISTS:
        mid = rpc.safe_create('mailing.list', ml)
        ids.append(mid)
    return ids


# ============================================================================
# 2. STUDIO FIELDS ON res.partner
# ============================================================================

def setup_consent_fields(rpc):
    print("\n" + "=" * 60)
    print("  2. CHAMPS RGPD sur res.partner")
    print("=" * 60)
    partner_mid = rpc.model_id('res.partner')
    existing = rpc.fields_get('res.partner')

    defs = []
    for code, label in CONSENT_CHANNELS:
        defs.extend([
            (f'x_rgpd_{code}_consent', f'Consentement {label}', 'boolean'),
            (f'x_rgpd_{code}_date', f'Date consentement {label}', 'date'),
            (f'x_rgpd_{code}_source', f'Source consentement {label}', 'char'),
        ])
    defs.extend([
        ('x_rgpd_last_interaction', 'Dernière interaction marketing', 'date'),
        ('x_rgpd_consent_ip', 'IP consentement', 'char'),
        ('x_rgpd_revalidation_due', 'Revalidation requise', 'boolean'),
        ('x_rgpd_revalidation_date', 'Date prochaine revalidation', 'date'),
        ('x_rgpd_consent_notes', 'Notes RGPD', 'text'),
    ])

    field_ids = {}
    for fname, flabel, ftype in defs:
        if fname in existing:
            print(f"  [exists] {fname}")
            fld = rpc.search('ir.model.fields', [('model', '=', 'res.partner'), ('name', '=', fname)])
            field_ids[fname] = fld[0] if fld else None
        else:
            fid = rpc.create('ir.model.fields', {
                'model': 'res.partner',
                'model_id': partner_mid,
                'name': fname,
                'field_description': flabel,
                'ttype': ftype,
                'store': True,
            })
            print(f"  [created] {fname} - {flabel} ({ftype})")
            field_ids[fname] = fid

    return field_ids


# ============================================================================
# 3. ONGLET RGPD VIA STUDIO (ir.ui.view)
# ============================================================================

def setup_studio_view(rpc):
    print("\n" + "=" * 60)
    print("  3. ONGLET RGPD sur fiche contact (Studio view)")
    print("=" * 60)

    view_name = 'res.partner.form.rgpd.tab'
    existing = rpc.search('ir.ui.view', [('name', '=', view_name)])
    if existing:
        print(f"  [exists] View {view_name} (id={existing[0]})")
        return existing[0]

    # Find the base partner form view (the one with internal_notes page)
    base_views = rpc.search_read('ir.ui.view', [
        ('model', '=', 'res.partner'),
        ('type', '=', 'form'),
        ('inherit_id', '=', False),
    ], ['id', 'name'], limit=1, order='priority')

    if not base_views:
        print("  [error] Cannot find base partner form view")
        return None

    inherit_id = base_views[0]['id']

    # Simple arch — use notebook xpath which is more reliable across versions
    arch = '''<form>
      <xpath expr="//notebook" position="inside">
        <page string="RGPD" name="rgpd_tab">
          <group string="Conformité RGPD">
            <group>
              <field name="x_rgpd_consent_ip" string="Adresse IP"/>
              <field name="x_rgpd_last_interaction" string="Dernière interaction"/>
            </group>
            <group>
              <field name="x_rgpd_revalidation_due" string="Revalidation requise"/>
              <field name="x_rgpd_revalidation_date" string="Prochaine revalidation"/>
            </group>
          </group>
          <group string="Consentements par canal">
            <group string="Newsletter">
              <field name="x_rgpd_newsletter_consent" string="Consentement"/>
              <field name="x_rgpd_newsletter_date" string="Date"/>
              <field name="x_rgpd_newsletter_source" string="Source"/>
            </group>
            <group string="Promotions">
              <field name="x_rgpd_promotions_consent" string="Consentement"/>
              <field name="x_rgpd_promotions_date" string="Date"/>
              <field name="x_rgpd_promotions_source" string="Source"/>
            </group>
            <group string="Événements">
              <field name="x_rgpd_events_consent" string="Consentement"/>
              <field name="x_rgpd_events_date" string="Date"/>
              <field name="x_rgpd_events_source" string="Source"/>
            </group>
            <group string="Catalogue">
              <field name="x_rgpd_catalogue_consent" string="Consentement"/>
              <field name="x_rgpd_catalogue_date" string="Date"/>
              <field name="x_rgpd_catalogue_source" string="Source"/>
            </group>
          </group>
          <group string="Notes">
            <field name="x_rgpd_consent_notes" nolabel="1" colspan="2" placeholder="Historique et notes de conformité RGPD..."/>
          </group>
        </page>
      </xpath>
    </form>'''

    try:
        vid = rpc.create('ir.ui.view', {
            'name': view_name,
            'model': 'res.partner',
            'inherit_id': inherit_id,
            'arch': arch,
            'type': 'form',
            'priority': 99,
        })
        print(f"  [created] Onglet RGPD (view id={vid})")
        return vid
    except Exception as e:
        print(f"  [error] View creation: {str(e)[:300]}")
        return None


# ============================================================================
# 4. FILTRE SEARCH VIEW (ajout filtres RGPD)
# ============================================================================

def setup_search_filters(rpc):
    print("\n" + "=" * 60)
    print("  4. FILTRES DE RECHERCHE RGPD (favoris partagés)")
    print("=" * 60)

    filters = [
        ('RGPD: Newsletter OK', "[('x_rgpd_newsletter_consent', '=', True)]"),
        ('RGPD: Promos OK', "[('x_rgpd_promotions_consent', '=', True)]"),
        ('RGPD: Événements OK', "[('x_rgpd_events_consent', '=', True)]"),
        ('RGPD: Revalidation requise', "[('x_rgpd_revalidation_due', '=', True)]"),
        ('RGPD: Aucun consentement', "[('x_rgpd_newsletter_consent', '=', False), ('x_rgpd_promotions_consent', '=', False), ('x_rgpd_events_consent', '=', False), ('x_rgpd_catalogue_consent', '=', False)]"),
    ]

    for name, domain in filters:
        existing = rpc.search('ir.filters', [('name', '=', name), ('model_id', '=', 'res.partner')])
        if existing:
            print(f"  [exists] {name}")
        else:
            try:
                rpc.create('ir.filters', {
                    'name': name,
                    'model_id': 'res.partner',
                    'domain': domain,
                    'is_default': False,
                    'user_id': False,
                })
                print(f"  [created] {name}")
            except Exception as e:
                print(f"  [error] {name}: {str(e)[:200]}")


# ============================================================================
# 5. AUTOMATED ACTIONS (log consent on subscription)
# ============================================================================

def setup_automated_actions(rpc):
    print("\n" + "=" * 60)
    print("  5. ACTIONS AUTOMATISÉES")
    print("=" * 60)

    partner_mid = rpc.model_id('res.partner')
    mc_mid = rpc.model_id('mailing.contact') if rpc.model_exists('mailing.contact') else None

    # --- 5a: Log consent on mailing list subscription ---
    name1 = "RGPD: Log consentement inscription mailing list"
    if mc_mid:
        existing = rpc.search('base.automation', [('name', '=', name1)])
        if existing:
            print(f"  [exists] {name1}")
        else:
            code1 = '''
import datetime
today = datetime.date.today().strftime('%Y-%m-%d')
for rec in records:
    email = rec.email
    if not email:
        continue
    partner = env['res.partner'].search([('email', '=ilike', email)], limit=1)
    if not partner:
        continue
    list_names = [l.name.lower() for l in rec.list_ids] if rec.list_ids else []
    list_name = list_names[0] if list_names else ''
    vals = {'x_rgpd_last_interaction': today}
    if 'newsletter' in list_name:
        vals.update({'x_rgpd_newsletter_consent': True, 'x_rgpd_newsletter_date': today, 'x_rgpd_newsletter_source': 'Formulaire site web'})
    elif 'promot' in list_name or 'offre' in list_name:
        vals.update({'x_rgpd_promotions_consent': True, 'x_rgpd_promotions_date': today, 'x_rgpd_promotions_source': 'Formulaire site web'})
    elif 'ement' in list_name or 'event' in list_name:
        vals.update({'x_rgpd_events_consent': True, 'x_rgpd_events_date': today, 'x_rgpd_events_source': 'Formulaire site web'})
    elif 'catalogue' in list_name:
        vals.update({'x_rgpd_catalogue_consent': True, 'x_rgpd_catalogue_date': today, 'x_rgpd_catalogue_source': 'Formulaire site web'})
    vals['x_rgpd_revalidation_due'] = False
    partner.write(vals)
'''
            try:
                rpc.create('base.automation', {
                    'name': name1,
                    'model_id': mc_mid,
                    'trigger': 'on_create',
                    'state': 'code',
                    'code': code1,
                    'active': True,
                })
                print(f"  [created] {name1}")
            except Exception as e:
                print(f"  [error] {name1}: {str(e)[:200]}")
    else:
        print(f"  [skip] mailing.contact not found (Email Marketing not installed?)")

    # --- 5b: Log consent on opt-out (unsubscribe) ---
    name2 = "RGPD: Log désinscription mailing list"
    if mc_mid:
        existing2 = rpc.search('base.automation', [('name', '=', name2)])
        if existing2:
            print(f"  [exists] {name2}")
        else:
            code2 = '''
for rec in records:
    if not rec.email:
        continue
    partner = env['res.partner'].search([('email', '=ilike', rec.email)], limit=1)
    if not partner:
        continue
    # Check which lists the contact opted out from
    for sub in rec.subscription_list_ids:
        if sub.opt_out:
            list_name = sub.list_id.name.lower()
            if 'newsletter' in list_name:
                partner.write({'x_rgpd_newsletter_consent': False})
            elif 'promot' in list_name or 'offre' in list_name:
                partner.write({'x_rgpd_promotions_consent': False})
            elif 'ement' in list_name or 'event' in list_name:
                partner.write({'x_rgpd_events_consent': False})
            elif 'catalogue' in list_name:
                partner.write({'x_rgpd_catalogue_consent': False})
'''
            try:
                rpc.create('base.automation', {
                    'name': name2,
                    'model_id': mc_mid,
                    'trigger': 'on_write',
                    'state': 'code',
                    'code': code2,
                    'active': True,
                })
                print(f"  [created] {name2}")
            except Exception as e:
                print(f"  [error] {name2}: {str(e)[:200]}")


# ============================================================================
# 6. CRON JOBS (revalidation + auto-blacklist)
# ============================================================================

def setup_crons(rpc):
    print("\n" + "=" * 60)
    print("  6. CRONS (revalidation + auto-blacklist)")
    print("=" * 60)

    partner_mid = rpc.model_id('res.partner')

    crons = [
        {
            'name': "RGPD: Vérification revalidation hebdomadaire",
            'interval_number': 1,
            'interval_type': 'weeks',
            'code': f'''
today = datetime.date.today()
threshold = today - datetime.timedelta(days={REVALIDATION_MONTHS * 30})
partners = env['res.partner'].search([
    ('x_rgpd_last_interaction', '<', threshold.strftime('%Y-%m-%d')),
    ('x_rgpd_last_interaction', '!=', False),
    ('x_rgpd_revalidation_due', '=', False),
    '|', '|', '|',
    ('x_rgpd_newsletter_consent', '=', True),
    ('x_rgpd_promotions_consent', '=', True),
    ('x_rgpd_events_consent', '=', True),
    ('x_rgpd_catalogue_consent', '=', True),
])
for p in partners:
    p.write({{'x_rgpd_revalidation_due': True, 'x_rgpd_revalidation_date': today.strftime('%Y-%m-%d')}})
''',
        },
        {
            'name': f"RGPD: Auto-révocation après {REVALIDATION_GRACE_DAYS}j sans réponse",
            'interval_number': 1,
            'interval_type': 'weeks',
            'code': f'''
today = datetime.date.today()
grace_limit = today - datetime.timedelta(days={REVALIDATION_GRACE_DAYS})
partners = env['res.partner'].search([
    ('x_rgpd_revalidation_due', '=', True),
    ('x_rgpd_revalidation_date', '<', grace_limit.strftime('%Y-%m-%d')),
    ('x_rgpd_revalidation_date', '!=', False),
])
for p in partners:
    p.write({{'x_rgpd_newsletter_consent': False, 'x_rgpd_promotions_consent': False, 'x_rgpd_events_consent': False, 'x_rgpd_catalogue_consent': False, 'x_rgpd_revalidation_due': False}})
''',
        },
    ]

    for c in crons:
        existing = rpc.search('ir.cron', [('name', '=', c['name'])])
        if existing:
            print(f"  [exists] {c['name']}")
            continue
        try:
            # Create server action first
            sa_id = rpc.create('ir.actions.server', {
                'name': c['name'],
                'model_id': partner_mid,
                'state': 'code',
                'code': c['code'],
            })
            rpc.create('ir.cron', {
                'name': c['name'],
                'model_id': partner_mid,
                'ir_actions_server_id': sa_id,
                'interval_number': c['interval_number'],
                'interval_type': c['interval_type'],
                'numbercall': -1,
                'active': True,
            })
            print(f"  [created] {c['name']} ({c['interval_type']})")
        except Exception as e:
            print(f"  [error] {c['name']}: {str(e)[:200]}")

    # Daily trace update — only if Email Marketing installed
    cron3 = "RGPD: MAJ dernière interaction depuis traces email"
    if not rpc.model_exists('mailing.trace'):
        print(f"  [skip] {cron3} — Email Marketing non installé")
        return
    existing3 = rpc.search('ir.cron', [('name', '=', cron3)])
    if existing3:
        print(f"  [exists] {cron3}")
    else:
        code3 = '''
today = datetime.date.today()
yesterday = today - datetime.timedelta(days=1)
traces = env['mailing.trace'].search([('trace_status', 'in', ['open', 'reply']), ('write_date', '>=', yesterday.strftime('%Y-%m-%d'))])
seen = set()
for t in traces:
    if not t.email or t.email in seen:
        continue
    seen.add(t.email)
    p = env['res.partner'].search([('email', '=ilike', t.email)], limit=1)
    if p:
        p.write({'x_rgpd_last_interaction': today.strftime('%Y-%m-%d'), 'x_rgpd_revalidation_due': False})
'''
        try:
            sa_id = rpc.create('ir.actions.server', {'name': cron3, 'model_id': partner_mid, 'state': 'code', 'code': code3})
            rpc.create('ir.cron', {'name': cron3, 'model_id': partner_mid, 'ir_actions_server_id': sa_id, 'interval_number': 1, 'interval_type': 'days', 'numbercall': -1, 'active': True})
            print(f"  [created] {cron3} (quotidien)")
        except Exception as e:
            print(f"  [error] {cron3}: {str(e)[:200]}")


# ============================================================================
# 7. MASS ACTIONS (server actions bound to contacts)
# ============================================================================

def setup_mass_actions(rpc):
    print("\n" + "=" * 60)
    print("  7. ACTIONS DE MASSE sur contacts")
    print("=" * 60)

    partner_mid = rpc.model_id('res.partner')

    actions = [
        {
            'name': 'RGPD: Enregistrer consentement (tous canaux)',
            'code': '''
today = datetime.date.today().strftime('%Y-%m-%d')
for p in records:
    p.write({
        'x_rgpd_newsletter_consent': True, 'x_rgpd_newsletter_date': today, 'x_rgpd_newsletter_source': 'Saisie manuelle',
        'x_rgpd_promotions_consent': True, 'x_rgpd_promotions_date': today, 'x_rgpd_promotions_source': 'Saisie manuelle',
        'x_rgpd_events_consent': True, 'x_rgpd_events_date': today, 'x_rgpd_events_source': 'Saisie manuelle',
        'x_rgpd_catalogue_consent': True, 'x_rgpd_catalogue_date': today, 'x_rgpd_catalogue_source': 'Saisie manuelle',
        'x_rgpd_last_interaction': today,
        'x_rgpd_revalidation_due': False,
    })
''',
        },
        {
            'name': 'RGPD: Révoquer tous les consentements',
            'code': '''
today = datetime.date.today().strftime('%Y-%m-%d')
for p in records:
    p.write({
        'x_rgpd_newsletter_consent': False,
        'x_rgpd_promotions_consent': False,
        'x_rgpd_events_consent': False,
        'x_rgpd_catalogue_consent': False,
        'x_rgpd_revalidation_due': False,
        'x_rgpd_consent_notes': (p.x_rgpd_consent_notes or '') + '\\n[' + today + '] Consentements révoqués manuellement',
    })
''',
        },
        {
            'name': 'RGPD: Marquer revalidation effectuée',
            'code': '''
today = datetime.date.today().strftime('%Y-%m-%d')
for p in records:
    p.write({
        'x_rgpd_revalidation_due': False,
        'x_rgpd_last_interaction': today,
        'x_rgpd_consent_notes': (p.x_rgpd_consent_notes or '') + '\\n[' + today + '] Revalidation confirmée',
    })
''',
        },
        {
            'name': 'RGPD: Enregistrer consentement Newsletter uniquement',
            'code': '''
today = datetime.date.today().strftime('%Y-%m-%d')
for p in records:
    p.write({
        'x_rgpd_newsletter_consent': True, 'x_rgpd_newsletter_date': today, 'x_rgpd_newsletter_source': 'Saisie manuelle',
        'x_rgpd_last_interaction': today,
    })
''',
        },
        {
            'name': 'RGPD: Enregistrer consentement Promotions uniquement',
            'code': '''
today = datetime.date.today().strftime('%Y-%m-%d')
for p in records:
    p.write({
        'x_rgpd_promotions_consent': True, 'x_rgpd_promotions_date': today, 'x_rgpd_promotions_source': 'Saisie manuelle',
        'x_rgpd_last_interaction': today,
    })
''',
        },
    ]

    for a in actions:
        existing = rpc.search('ir.actions.server', [('name', '=', a['name'])])
        if existing:
            print(f"  [exists] {a['name']}")
        else:
            try:
                rpc.create('ir.actions.server', {
                    'name': a['name'],
                    'model_id': partner_mid,
                    'binding_model_id': partner_mid,
                    'binding_type': 'action',
                    'state': 'code',
                    'code': a['code'],
                })
                print(f"  [created] {a['name']}")
            except Exception as e:
                print(f"  [error] {a['name']}: {str(e)[:200]}")


# ============================================================================
# 8. MARKETING AUTOMATION CAMPAIGN (revalidation email)
# ============================================================================

def setup_marketing_automation(rpc):
    print("\n" + "=" * 60)
    print("  8. CAMPAGNE MARKETING AUTOMATION (revalidation)")
    print("=" * 60)

    # Check if marketing automation is installed
    if not rpc.model_exists('marketing.campaign'):
        ma_model = None
    else:
        ma_model = rpc.model_id('marketing.campaign')
    if not ma_model:
        print("  [skip] Marketing Automation non installé")
        return

    campaign_name = "RGPD: Revalidation consentement"
    existing = rpc.search('marketing.campaign', [('name', '=', campaign_name)])
    if existing:
        print(f"  [exists] {campaign_name}")
        return existing[0]

    try:
        # Create the campaign
        camp_id = rpc.create('marketing.campaign', {
            'name': campaign_name,
            'model_id': rpc.model_id('res.partner'),
            'domain': "[('x_rgpd_revalidation_due', '=', True)]",
            'state': 'draft',
        })
        print(f"  [created] Campagne '{campaign_name}' (id={camp_id})")
        print(f"  [info] Campagne créée en brouillon. Étapes manuelles :")
        print(f"         1. Aller dans Marketing > Marketing Automation")
        print(f"         2. Ouvrir la campagne '{campaign_name}'")
        print(f"         3. Ajouter une activité 'Envoyer un email'")
        print(f"         4. Configurer le template email de revalidation")
        print(f"         5. Démarrer la campagne")
        return camp_id
    except Exception as e:
        print(f"  [error] {campaign_name}: {str(e)[:200]}")
        return None


# ============================================================================
# 9. WEBSITE FORM SNIPPET (consent checkboxes)
# ============================================================================

def setup_website_page(rpc):
    print("\n" + "=" * 60)
    print("  9. PAGE WEB /preferences (gestion consentements)")
    print("=" * 60)

    if not rpc.model_exists('website.page'):
        website_model = None
    else:
        website_model = rpc.model_id('website.page')
    if not website_model:
        print("  [skip] Website non installé")
        return

    existing = rpc.search('website.page', [('url', '=', '/preferences')])
    if existing:
        print(f"  [exists] Page /preferences")
        return

    html = '''
<section class="container py-5">
  <h2 class="text-center mb-4">Gestion de vos préférences marketing</h2>
  <p class="text-center text-muted mb-5">
    Conformément au RGPD, vous pouvez gérer vos consentements ci-dessous.
  </p>
  <div class="row justify-content-center">
    <div class="col-md-8">
      <div class="card shadow-sm">
        <div class="card-body">
          <h5 class="card-title mb-4">Vos abonnements</h5>
          <p class="text-muted">
            Pour gérer vos abonnements, cliquez sur le lien de désinscription
            dans nos emails ou contactez-nous à
            <a href="mailto:rgpd@votreentreprise.com">rgpd@votreentreprise.com</a>.
          </p>
          <hr/>
          <ul class="list-unstyled">
            <li class="py-2"><strong>Newsletter</strong> — Actualités et contenus</li>
            <li class="py-2"><strong>Promotions &amp; Offres</strong> — Offres commerciales</li>
            <li class="py-2"><strong>Événements</strong> — Invitations et webinaires</li>
            <li class="py-2"><strong>Catalogue produits</strong> — Nouveautés produits</li>
          </ul>
          <hr/>
          <p class="small text-muted">
            Vos données sont traitées conformément à notre
            <a href="/privacy">politique de confidentialité</a>.
            Vous pouvez exercer vos droits (accès, rectification, suppression)
            en nous écrivant à rgpd@votreentreprise.com.
          </p>
        </div>
      </div>
    </div>
  </div>
</section>
'''

    try:
        view_id = rpc.create('ir.ui.view', {
            'name': 'RGPD Preferences Page',
            'type': 'qweb',
            'arch': f'<t t-name="website.rgpd_preferences"><t t-call="website.layout">{html}</t></t>',
            'key': 'website.rgpd_preferences',
        })

        rpc.create('website.page', {
            'name': 'Préférences Marketing',
            'url': '/preferences',
            'view_id': view_id,
            'is_published': True,
            'website_indexed': False,
        })
        print(f"  [created] Page /preferences (published)")
    except Exception as e:
        print(f"  [error] Page /preferences: {str(e)[:300]}")


# ============================================================================
# MAIN
# ============================================================================

def main():
    parser = argparse.ArgumentParser(
        description='Setup RGPD/GDPR compliance on Odoo Online (SaaS)',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
Examples:
  python3 setup_rgpd_saas.py --url https://mydb.odoo.com --db mydb --login admin --password admin
  python3 setup_rgpd_saas.py --url https://test.odoo.com --db test-db --login user@email.com --password secret
        ''',
    )
    parser.add_argument('--url', required=True, help='Odoo URL')
    parser.add_argument('--db', required=True, help='Database name')
    parser.add_argument('--login', required=True, help='Login')
    parser.add_argument('--password', required=True, help='Password')
    args = parser.parse_args()

    try:
        rpc = OdooRPC(args.url, args.db, args.login, args.password)
    except Exception as e:
        print(f"Connection failed: {e}")
        sys.exit(1)

    print("\n" + "#" * 60)
    print("#  SETUP RGPD/GDPR COMPLET — Odoo SaaS")
    print("#  Script Softeam v1.0")
    print("#" * 60)

    setup_mailing_lists(rpc)
    setup_consent_fields(rpc)
    setup_studio_view(rpc)
    setup_search_filters(rpc)
    setup_automated_actions(rpc)
    setup_crons(rpc)
    setup_mass_actions(rpc)
    setup_marketing_automation(rpc)
    setup_website_page(rpc)

    print("\n" + "#" * 60)
    print("#  SETUP TERMINÉ")
    print("#" * 60)
    print(f"""
Créé automatiquement :

 1. MAILING LISTS .............. 4 listes (Newsletter, Promos, Événements, Catalogue)
 2. CHAMPS RGPD ................ 17 champs x_rgpd_* sur res.partner
 3. ONGLET RGPD ................ Vue Studio sur fiche contact (tableau consentements)
 4. FILTRES RECHERCHE .......... 5 filtres RGPD sur les contacts
 5. ACTIONS AUTOMATISÉES ....... 2 (log inscription + log désinscription)
 6. CRONS ...................... 3 (revalidation hebdo + auto-révocation + MAJ interactions)
 7. ACTIONS DE MASSE ........... 5 (consentement tous/newsletter/promos, révocation, revalidation)
 8. MARKETING AUTOMATION ....... 1 campagne brouillon (revalidation email)
 9. PAGE WEB ................... /preferences (gestion consentements)

Seule étape manuelle restante :
 → Marketing Automation : configurer le template email de revalidation dans la campagne créée

Le script est idempotent : vous pouvez le relancer sans risque de doublon.
""")


if __name__ == '__main__':
    main()
