import base64
from xml.etree import ElementTree as ET
from xml.dom import minidom
from odoo import fields, models
from odoo.exceptions import UserError

# Namespace officiel CIEL DTI+ (XSD v1.0.24 — novembre 2025)
NS = 'http://douane.finances.gouv.fr/app/ciel/dtiplus/v1'
NSP = '{' + NS + '}'


def _vol(v):
    """VolumeType XSD : décimal positif à 5 décimales."""
    return f'{max(0.0, float(v or 0)):.5f}'


def _vol_stock(v):
    """VolumeStockType XSD : décimal (peut être négatif) à 5 décimales."""
    return f'{float(v or 0):.5f}'


def _e(parent, tag):
    return ET.SubElement(parent, NSP + tag)


def _ev(parent, tag, value):
    el = ET.SubElement(parent, NSP + tag)
    el.text = str(value)
    return el


class BreweryDrmDti(models.AbstractModel):
    """
    Export XML DTI+ pour import dans CIEL (portail douanes françaises).

    Conforme au XSD v1.0.24 / documentation fonctionnelle v18 (nov. 2025).
    Namespace : http://douane.finances.gouv.fr/app/ciel/dtiplus/v1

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
        if len(num) != 13:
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
            for line in da.sorted(lambda l: l.excise_category_id.degree_min):
                self._produit_da(da_el, line)

        # Droits suspendus (HD — fermenteurs)
        hd = period.line_ids.filtered(lambda l: l.zone_type == 'suspensif')
        if hd:
            ds_el = _e(root, 'droits-suspendus')
            for line in hd.sorted(lambda l: l.excise_category_id.degree_min):
                self._produit_hd(ds_el, line)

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

    def _produit_hd(self, parent, line):
        """
        Balance droits suspendus (HD).
        Mapping :
          entries_hl → volume-produit  (brassage/fabrication)
          exits_hl   → sorties-avec-paiement-annee-courante  (mise à conso = DA dû)
        """
        cat = line.excise_category_id
        p = _e(parent, 'produit')
        _ev(p, 'libelle-personnalise', (cat.name or '')[:200])
        _ev(p, 'libelle-fiscal', cat.libelle_fiscal_dti)
        if line.avg_degree and line.avg_degree > 0.5:
            _ev(p, 'tav', f'{line.avg_degree:.2f}')

        bs = _e(p, 'balance-stock')
        _ev(bs, 'stock-debut-periode', _vol_stock(line.stock_opening_hl))

        if line.entries_hl:
            ep = _e(bs, 'entrees-periode')
            _ev(ep, 'volume-produit', _vol(line.entries_hl))

        if line.exits_hl:
            sp = _e(bs, 'sorties-periode')
            samd = _e(sp, 'sorties-avec-paiement-droits')
            _ev(samd, 'sorties-avec-paiement-annee-courante', _vol(line.exits_hl))

        _ev(bs, 'stock-fin-periode', _vol_stock(line.stock_closing_hl))
        if line.notes:
            _ev(p, 'observations', line.notes[:512])

    def _produit_da(self, parent, line):
        """
        Balance droits acquittés (DA).
        Mapping :
          entries_hl → achats
          exits_hl   → ventes
        """
        cat = line.excise_category_id
        p = _e(parent, 'produit')
        _ev(p, 'libelle-personnalise', (cat.name or '')[:200])
        _ev(p, 'libelle-fiscal', cat.libelle_fiscal_dti)
        if line.avg_degree and line.avg_degree > 0.5:
            _ev(p, 'tav', f'{line.avg_degree:.2f}')

        bs = _e(p, 'balance-stock')
        _ev(bs, 'stock-debut-periode', _vol_stock(line.stock_opening_hl))

        if line.entries_hl:
            ep = _e(bs, 'entrees-periode')
            _ev(ep, 'achats', _vol(line.entries_hl))

        if line.exits_hl:
            sp = _e(bs, 'sorties-periode')
            _ev(sp, 'ventes', _vol(line.exits_hl))

        _ev(bs, 'stock-fin-periode', _vol_stock(line.stock_closing_hl))
        if line.notes:
            _ev(p, 'observations', line.notes[:512])

    def _to_xml(self, root):
        raw = ET.tostring(root, encoding='unicode')
        pretty = minidom.parseString(raw).toprettyxml(indent='  ', encoding='UTF-8')
        return pretty
