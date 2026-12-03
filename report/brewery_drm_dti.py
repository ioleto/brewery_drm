import base64
import re
from collections import OrderedDict
from xml.etree import ElementTree as ET
from xml.dom import minidom
from odoo import fields, models
from odoo.exceptions import UserError

# Namespace officiel CIEL DTI+ (XSD v1.0.25 — avril 2026)
NS = 'http://douane.finances.gouv.fr/app/ciel/dtiplus/v1'
NSP = '{' + NS + '}'


def _vol(v):
    """VolumeType XSD : décimal positif à 5 décimales."""
    return f'{max(0.0, float(v or 0)):.5f}'


def _vol_stock(v):
    """VolumeStockType XSD : décimal (peut être négatif) à 5 décimales."""
    return f'{float(v or 0):.5f}'


# Longueurs maximales imposées par le XSD DTI+ (v1.0.25)
MAX_LIBELLE = 100      # libelle-personnalise
MAX_OBSERVATIONS = 250  # observations

# NumeroAcciseType (XSD) : 2 lettres + 11 alphanumériques
NUM_ACCISE_RE = re.compile(r'^[A-Za-z]{2}[0-9A-Za-z]{11}$')


def _xsd_text(value, max_len):
    """
    Texte libre XSD (libelle-personnalise, observations) : le motif du XSD
    interdit la chaîne « CDATA » ; longueur maximale `max_len` caractères.
    """
    text = (value or '').replace('CDATA', 'C-DATA')
    return text[:max_len]


def _tav(degree):
    """tavType : décimal à 2 décimales, 0,5 < x < 100 ; None si hors bornes."""
    tav = round(float(degree or 0.0), 2)
    if 0.5 < tav < 100:
        return f'{tav:.2f}'
    return None


def _e(parent, tag):
    return ET.SubElement(parent, NSP + tag)


def _ev(parent, tag, value):
    el = ET.SubElement(parent, NSP + tag)
    el.text = str(value)
    return el


class BreweryDrmDti(models.AbstractModel):
    """
    Export XML DTI+ pour import dans CIEL (portail douanes françaises).

    Conforme au XSD v1.0.25 / documentation fonctionnelle v19 (avril 2026),
    validé par les tests (tests/data/ciel-dti-plus_v1.0.25.xsd).
    Namespace : http://douane.finances.gouv.fr/app/ciel/dtiplus/v1

    Pertes (emplacements de zone « Pertes ») : déclarées en « autres-sorties »
    (HD : sorties-sans-paiement-droits ; DA : sorties-periode), jamais en
    sortie avec paiement des droits. Le XSD impose alors une observation
    (RG18) : elle est générée automatiquement.

    Seules les balances de stocks sont exportées (HD + DA).
    Les CRD, documents d'accompagnement et statistiques
    restent à saisir manuellement dans CIEL après import.
    """
    _name = 'brewery.drm.dti'
    _description = 'Export DTI+ XML CIEL'

    def action_export(self, period):
        company = period.company_id

        # ── Validations ───────────────────────────────────────────────
        if not company.numero_agrement_accise:
            raise UserError(
                'Le numéro d\'agrément accise n\'est pas renseigné sur la société.\n'
                'Paramètres → Sociétés → onglet "Contributions indirectes".'
            )
        num = company.numero_agrement_accise.strip()
        if not NUM_ACCISE_RE.match(num):
            raise UserError(
                f'Le numéro d\'agrément "{num}" doit faire exactement 13 caractères '
                f'(2 lettres + 11 alphanumériques, ex : FR00012345678).'
            )

        no_fiscal = period.line_ids.filtered(
            lambda l: not l.excise_category_id.libelle_fiscal_dti
        )
        if no_fiscal:
            cats = ', '.join(set(no_fiscal.mapped('excise_category_id.name')))
            raise UserError(
                f'Libellé fiscal DTI+ manquant pour : {cats}\n'
                f'Inventaire → Douanes/DRM → Catégories d\'accise → champ "Libellé fiscal DTI+".'
            )

        # ── Construction XML ──────────────────────────────────────────
        ET.register_namespace('', NS)
        root = ET.Element(NSP + 'mouvements-balances')

        pt = _e(root, 'periode-taxation')
        _ev(pt, 'mois', period.date_from.month)
        _ev(pt, 'annee', period.date_from.year)
        _ev(root, 'identification-redevable', num)

        # ORDRE OBLIGATOIRE XSD (xsd:sequence strict) :
        # droits-acquittes AVANT droits-suspendus

        # Droits acquittés (DA — stock bouteilles)
        da = period.line_ids.filtered(lambda l: l.zone_type == 'acquitte')
        if da:
            da_el = _e(root, 'droits-acquittes')
            for agg in self._aggregate_by_category(da):
                self._produit_da(da_el, agg)

        # Droits suspendus (HD — fermenteurs)
        hd = period.line_ids.filtered(lambda l: l.zone_type == 'suspensif')
        if hd:
            ds_el = _e(root, 'droits-suspendus')
            for agg in self._aggregate_by_category(hd):
                self._produit_hd(ds_el, agg)

        xml_bytes = self._to_xml(root)
        fname = f'DTI_DRM_{period.date_from.strftime("%Y_%m")}_{num}.xml'

        att = self.env['ir.attachment'].create({
            'name': fname,
            'type': 'binary',
            'datas': base64.b64encode(xml_bytes),
            'res_model': 'brewery.drm.period',
            'res_id': period.id,
            'mimetype': 'application/xml',
        })
        return {
            'type': 'ir.actions.act_url',
            'url': f'/web/content/{att.id}?download=true',
            'target': 'self',
        }

    def _aggregate_by_category(self, lines):
        """
        Regroupe les lignes DRM (une par lot/cuve Odoo) par catégorie
        d'accise, car le XSD DTI+ n'admet qu'un seul <produit> — donc un
        seul libelle-personnalise — par catégorie et par zone. Sans ce
        regroupement, deux cuves de la même catégorie (ex. "Blonde > 2.8")
        produisent deux <produit> avec le même libellé, ce que CIEL rejette.

        Le TAV (degré) est pondéré par les volumes de chaque lot plutôt
        que simplement moyenné, pour rester représentatif quand les lots
        d'une même catégorie ont des degrés légèrement différents.
        """
        grouped = OrderedDict()
        for line in lines.sorted(lambda l: l.excise_category_id.degree_min):
            cat = line.excise_category_id
            agg = grouped.setdefault(cat.id, {
                'category': cat,
                'stock_opening_hl': 0.0,
                'entries_hl': 0.0,
                'exits_hl': 0.0,
                'loss_hl': 0.0,
                'stock_closing_hl': 0.0,
                'degree_weight': 0.0,
                'degree_sum': 0.0,
                'notes': [],
            })
            agg['stock_opening_hl'] += line.stock_opening_hl
            agg['entries_hl'] += line.entries_hl
            agg['exits_hl'] += line.exits_hl
            agg['loss_hl'] += line.loss_hl
            agg['stock_closing_hl'] += line.stock_closing_hl
            weight = line.exits_hl or line.entries_hl or 0.0
            agg['degree_weight'] += weight
            agg['degree_sum'] += weight * (line.avg_degree or 0.0)
            if line.notes:
                agg['notes'].append(line.notes)

        result = []
        for agg in grouped.values():
            agg['avg_degree'] = (
                agg['degree_sum'] / agg['degree_weight'] if agg['degree_weight'] else 0.0
            )
            agg['notes'] = '\n'.join(agg['notes'])
            result.append(agg)
        return result

    @staticmethod
    def _libelle(cat):
        """libelle-personnalise : 1 à 100 caractères (XSD)."""
        return _xsd_text(cat.name or cat.libelle_fiscal_dti, MAX_LIBELLE)

    @staticmethod
    def _observations(agg):
        """
        Observations de la balance (250 caractères max). Obligatoires dès
        qu'« autres-sorties » est renseigné (RG18) : on y mentionne les pertes.
        """
        parts = []
        if agg['loss_hl'] >= 0.000005:
            parts.append(
                f'Pertes (casse, destruction) : {agg["loss_hl"]:.5f} hl'
            )
        if agg['notes']:
            parts.append(agg['notes'])
        return _xsd_text(' | '.join(parts), MAX_OBSERVATIONS)

    def _produit_hd(self, parent, agg):
        """
        Balance droits suspendus (HD).
        Mapping :
          entries_hl → volume-produit  (brassage/fabrication)
          exits_hl − pertes → sorties-avec-paiement-annee-courante  (mise à conso = DA dû)
          pertes            → sorties-sans-paiement-droits / autres-sorties
        """
        cat = agg['category']
        p = _e(parent, 'produit')
        _ev(p, 'libelle-personnalise', self._libelle(cat))
        _ev(p, 'libelle-fiscal', cat.libelle_fiscal_dti)
        tav = _tav(agg['avg_degree'])
        if tav:
            _ev(p, 'tav', tav)

        # XSD : observations AVANT balance-stock
        obs = self._observations(agg)
        if obs:
            _ev(p, 'observations', obs)

        bs = _e(p, 'balance-stock')
        _ev(bs, 'stock-debut-periode', _vol_stock(agg['stock_opening_hl']))

        if agg['entries_hl']:
            ep = _e(bs, 'entrees-periode')
            _ev(ep, 'volume-produit', _vol(agg['entries_hl']))

        net = max(agg['exits_hl'] - agg['loss_hl'], 0.0)
        if net or agg['loss_hl']:
            sp = _e(bs, 'sorties-periode')
            if net:
                samd = _e(sp, 'sorties-avec-paiement-droits')
                _ev(samd, 'sorties-avec-paiement-annee-courante', _vol(net))
            if agg['loss_hl']:
                ssp = _e(sp, 'sorties-sans-paiement-droits')
                _ev(ssp, 'autres-sorties', _vol(agg['loss_hl']))

        _ev(bs, 'stock-fin-periode', _vol_stock(agg['stock_closing_hl']))

    def _produit_da(self, parent, agg):
        """
        Balance droits acquittés (DA).
        Mapping :
          entries_hl → achats
          exits_hl − pertes → ventes
          pertes            → autres-sorties
        """
        cat = agg['category']
        p = _e(parent, 'produit')
        _ev(p, 'libelle-personnalise', self._libelle(cat))
        _ev(p, 'libelle-fiscal', cat.libelle_fiscal_dti)
        tav = _tav(agg['avg_degree'])
        if tav:
            _ev(p, 'tav', tav)

        # XSD : observations AVANT balance-stock
        obs = self._observations(agg)
        if obs:
            _ev(p, 'observations', obs)

        bs = _e(p, 'balance-stock')
        _ev(bs, 'stock-debut-periode', _vol_stock(agg['stock_opening_hl']))

        if agg['entries_hl']:
            ep = _e(bs, 'entrees-periode')
            _ev(ep, 'achats', _vol(agg['entries_hl']))

        net = max(agg['exits_hl'] - agg['loss_hl'], 0.0)
        if net or agg['loss_hl']:
            sp = _e(bs, 'sorties-periode')
            if net:
                _ev(sp, 'ventes', _vol(net))
            if agg['loss_hl']:
                _ev(sp, 'autres-sorties', _vol(agg['loss_hl']))

        _ev(bs, 'stock-fin-periode', _vol_stock(agg['stock_closing_hl']))

    def _to_xml(self, root):
        raw = ET.tostring(root, encoding='unicode')
        pretty = minidom.parseString(raw).toprettyxml(indent='  ', encoding='UTF-8')
        return pretty
