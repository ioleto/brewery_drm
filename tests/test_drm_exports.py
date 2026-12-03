import base64
import io
import os
from datetime import datetime
from unittest import skipIf

from lxml import etree

from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import BreweryDrmCommon

try:
    import openpyxl
except ImportError:  # pragma: no cover
    openpyxl = None

NS = 'http://douane.finances.gouv.fr/app/ciel/dtiplus/v1'
XSD_PATH = os.path.join(os.path.dirname(__file__), 'data', 'ciel-dti-plus_v1.0.25.xsd')


def _q(tag):
    return '{%s}%s' % (NS, tag)


def _local(el):
    return etree.QName(el).localname


@tagged('post_install', '-at_install', 'brewery_drm')
class TestDrmExports(BreweryDrmCommon):
    """Export DTI+ (XSD officiel v1.0.25) et export Excel avec pertes."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with open(XSD_PATH, 'rb') as f:
            cls.schema = etree.XMLSchema(etree.parse(f))

    # ── Helpers ─────────────────────────────────────────────────────────
    def _attachment(self, action):
        att_id = int(action['url'].split('/web/content/')[1].split('?')[0])
        return self.env['ir.attachment'].browse(att_id)

    def _export_xml(self, period):
        if period.state == 'computed':
            period.action_validate()
        att = self._attachment(period.action_export_dti())
        return etree.fromstring(att.raw)

    def _assert_valid(self, root):
        try:
            self.schema.assertValid(root)
        except etree.DocumentInvalid as e:
            self.fail(f'XML DTI+ invalide : {e}')

    def _period_with_losses(self):
        """Scénarios A (perte après embouteillage) + D (perte en suspensif) + C."""
        lot_a = self._lot(self.beer_bulk, 'A-001')
        lot_c = self._lot(self.beer_bulk, 'C-001')
        lot_d = self._lot(self.beer_bulk, 'D-001')
        self._move(self.beer_bulk, 1000, self.loc_tank, self.loc_paid, lot_a)
        self._move(self.beer_bulk, 33, self.loc_paid, self.loc_loss, lot_a,
                   when=datetime(2026, 5, 20, 9, 0))
        self._move(self.beer_bulk, 50, self.loc_tank, self.loc_loss, lot_d)
        self._move(self.beer_bulk, 10, self.loc_paid, self.loc_loss, lot_c)
        return self._compute(self._period())

    # ── XML DTI+ ────────────────────────────────────────────────────────
    def test_xml_reference_valid(self):
        lot = self._lot(self.beer_bulk, 'REF-001')
        self._move(self.beer_bulk, 650, self.loc_tank, self.loc_paid, lot)
        root = self._export_xml(self._compute(self._period()))
        self._assert_valid(root)
        hd = root.find(f'{_q("droits-suspendus")}/{_q("produit")}')
        paid = hd.find('.//' + _q('sorties-avec-paiement-annee-courante'))
        self.assertEqual(paid.text, '6.50000')
        self.assertIsNone(hd.find(_q('observations')))

    def test_xml_losses_valid_and_ordered(self):
        root = self._export_xml(self._period_with_losses())
        self._assert_valid(root)

        # Racine : periode-taxation, identification-redevable, DA, HD
        self.assertEqual([_local(c) for c in root], [
            'periode-taxation', 'identification-redevable',
            'droits-acquittes', 'droits-suspendus'])
        self.assertEqual(len(root.find(_q('identification-redevable')).text), 13)

        for zone in ('droits-acquittes', 'droits-suspendus'):
            produits = root.find(_q(zone)).findall(_q('produit'))
            # Une seule balance par catégorie et par zone (lots regroupés)
            self.assertEqual(len(produits), 1)
            produit = produits[0]
            self.assertEqual([_local(c) for c in produit], [
                'libelle-personnalise', 'libelle-fiscal', 'tav',
                'observations', 'balance-stock'])
            self.assertEqual(produit.find(_q('tav')).text, '6.00')

        hd = root.find(f'{_q("droits-suspendus")}/{_q("produit")}')
        sorties = hd.find(f'{_q("balance-stock")}/{_q("sorties-periode")}')
        self.assertEqual([_local(c) for c in sorties], [
            'sorties-avec-paiement-droits', 'sorties-sans-paiement-droits'])
        self.assertEqual(
            sorties.find('.//' + _q('sorties-avec-paiement-annee-courante')).text, '9.67000')
        # Pertes HD : 0,33 (A, après embouteillage) + 0,50 (D, en cuve)
        self.assertEqual(sorties.find('.//' + _q('autres-sorties')).text, '0.83000')

        da = root.find(f'{_q("droits-acquittes")}/{_q("produit")}')
        bs = da.find(_q('balance-stock'))
        self.assertEqual(bs.find(f'{_q("entrees-periode")}/{_q("achats")}').text, '9.67000')
        da_sorties = bs.find(_q('sorties-periode'))
        self.assertEqual([_local(c) for c in da_sorties], ['autres-sorties'])
        self.assertEqual(da_sorties.find(_q('autres-sorties')).text, '0.10000')

    def test_xml_rg18_observation_when_other_exits(self):
        """RG18 : autres-sorties > 0 ⇒ observations non vide (HD et DA)."""
        root = self._export_xml(self._period_with_losses())
        for produit in root.iter(_q('produit')):
            other = produit.find('.//' + _q('autres-sorties'))
            if other is not None and float(other.text) > 0:
                obs = produit.find(_q('observations'))
                self.assertIsNotNone(obs)
                self.assertTrue(obs.text and obs.text.strip())

    def test_xml_length_limits_and_cdata(self):
        """Libellé ≤ 100, observations ≤ 250, jamais « CDATA »."""
        self.category.name = 'Bière CDATA ' + 'x' * 150
        period = self._period_with_losses()
        period.line_ids.write({'notes': 'Casse <![CDATA[ chariot ]]> ' + 'y' * 400})
        root = self._export_xml(period)
        self._assert_valid(root)
        for produit in root.iter(_q('produit')):
            libelle = produit.find(_q('libelle-personnalise')).text
            obs = produit.find(_q('observations')).text
            self.assertLessEqual(len(libelle), 100)
            self.assertLessEqual(len(obs), 250)
            self.assertNotIn('CDATA', libelle)
            self.assertNotIn('CDATA', obs)
            self.assertIn('Pertes', obs)

    def test_xml_tav_boundaries(self):
        """tav : 0,5 < x < 100 avec 2 décimales (sinon omis)."""
        period = self._period()
        for degree in (0.504, 0.506, 99.996):
            cat = self.category.copy({'name': f'Cat {degree}',
                                      'degree_min': degree + 1000})
            self.env['brewery.drm.line'].create({
                'period_id': period.id, 'excise_category_id': cat.id,
                'zone_type': 'suspensif', 'exits_hl': 1.0, 'avg_degree': degree,
            })
        period.state = 'computed'
        self._assert_valid(self._export_xml(period))

    def test_xml_invalid_excise_number(self):
        lot = self._lot(self.beer_bulk, 'REF-003')
        self._move(self.beer_bulk, 650, self.loc_tank, self.loc_paid, lot)
        period = self._compute(self._period())
        period.action_validate()
        self.company.numero_agrement_accise = '1234567890123'  # 13 car. mais motif faux
        with self.assertRaises(UserError):
            period.action_export_dti()

    def test_xml_fiscal_labels_exist_in_xsd(self):
        """Chaque libellé fiscal proposé existe dans l'énumération du XSD."""
        xsd = etree.parse(XSD_PATH)
        xs = 'http://www.w3.org/2001/XMLSchema'
        enum = set(xsd.xpath(
            '//xs:simpleType[@name="LibelleFiscalType"]//xs:enumeration/@value',
            namespaces={'xs': xs}))
        selection = self.env['brewery.excise.category']._fields['libelle_fiscal_dti'].selection
        missing = [key for key, _label in selection if key not in enum]
        self.assertFalse(missing, f'Libellés absents du XSD : {missing}')

    # ── Excel ───────────────────────────────────────────────────────────
    @skipIf(openpyxl is None, 'openpyxl requis pour relire le fichier Excel')
    def test_excel_losses(self):
        period = self._period_with_losses()
        period.action_validate()
        att = self._attachment(period.action_export_excel())
        wb = openpyxl.load_workbook(io.BytesIO(att.raw))
        self.assertEqual(wb.sheetnames, ['DRM_2026_05', 'Récapitulatif DA', 'Traçabilité lots'])

        ws = wb['DRM_2026_05']
        rows = [[c.value for c in r] for r in ws.iter_rows()]
        headers = [r for r in rows if r[0] == 'N° Lot']
        self.assertEqual(len(headers), 2)  # tableaux HD et DA
        for h in headers:
            self.assertEqual(h[6], 'Dont pertes (HL)')
        total_hd = next(r for r in rows if r[0] == 'TOTAL DROITS SUSPENDUS')
        self.assertAlmostEqual(total_hd[6], 0.83, places=4)
        self.assertAlmostEqual(total_hd[11], 239.04, places=2)
        total_da = next(r for r in rows if r[0] == 'TOTAL DROITS ACQUITTÉS')
        self.assertAlmostEqual(total_da[6], 0.10, places=4)

        # Bloc pertes : titre puis une ligne par entrée du compte rendu
        idx = next(i for i, r in enumerate(rows) if r[0] == 'PERTES (casse, destruction)')
        block = [rows[i][0] for i in range(idx + 1, idx + 1 + len(
            period.loss_report.split('\n')))]
        self.assertEqual(block, period.loss_report.split('\n'))

        # Récapitulatif
        recap = [[c.value for c in r] for r in wb['Récapitulatif DA'].iter_rows()]
        head = next(r for r in recap if r[0] == 'Catégorie')
        self.assertEqual(head[1:3], ['Sorties taxées HD (HL)', 'Pertes (HL)'])
        cat_row = recap[recap.index(head) + 1]
        self.assertAlmostEqual(cat_row[1], 9.67, places=4)
        self.assertAlmostEqual(cat_row[2], 0.83, places=4)
        self.assertAlmostEqual(cat_row[3], 6.0, places=4)
        self.assertAlmostEqual(cat_row[6], 239.04, places=2)
        total = next(r for r in recap if r[0] == 'TOTAL DA DÛ CE MOIS')
        self.assertAlmostEqual(total[6], 239.04, places=2)
