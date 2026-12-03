from datetime import datetime

from psycopg2 import IntegrityError

from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import BreweryDrmCommon, DEGREE, RATE


@tagged('post_install', '-at_install', 'brewery_drm')
class TestDrmLosses(BreweryDrmCommon):
    """Zone « Pertes » : volumes retirés de la base taxable."""

    # ── Référence ───────────────────────────────────────────────────────
    def test_reference_650l(self):
        """650 L suspensif → acquitté = 6,5 hl × 6° × 4,12 = 160,68 €."""
        lot = self._lot(self.beer_bulk, 'REF-001')
        self._move(self.beer_bulk, 650, self.loc_tank, self.loc_paid, lot)
        period = self._compute(self._period())

        self.assertEqual(period.state, 'computed')
        self.assertAlmostEqual(self._sum(period, 'suspensif', 'exits_hl'), 6.5, places=4)
        self.assertAlmostEqual(self._sum(period, 'acquitte', 'entries_hl'), 6.5, places=4)
        self.assertAlmostEqual(period.total_da_amount, 160.68, places=2)
        self.assertAlmostEqual(period.total_loss_hl, 0.0, places=6)
        self.assertFalse(period.loss_report)

    def test_reference_bottling_only(self):
        """Même référence en mode « embouteillage uniquement »."""
        lot = self._lot(self.beer_bulk, 'REF-002')
        self._move(self.beer_bulk, 650, self.loc_tank, self.loc_paid, lot)
        period = self._compute(self._period('bottling_only'))
        self.assertAlmostEqual(period.total_da_amount, 160.68, places=2)

    # ── A : perte en acquitté d'un lot embouteillé sur la période ───────
    def _scenario_a(self, method):
        lot = self._lot(self.beer_bulk, 'A-001')
        self._move(self.beer_bulk, 1000, self.loc_tank, self.loc_paid, lot)
        self._move(self.beer_bulk, 33, self.loc_paid, self.loc_loss, lot,
                   when=datetime(2026, 5, 20, 9, 0))
        return self._compute(self._period(method))

    def _assert_scenario_a(self, period):
        hd = self._lines(period, 'suspensif')
        da = self._lines(period, 'acquitte')
        self.assertAlmostEqual(sum(hd.mapped('exits_hl')), 10.0, places=4)
        self.assertAlmostEqual(sum(hd.mapped('loss_hl')), 0.33, places=4)
        self.assertAlmostEqual(sum(hd.mapped('net_exits_hl')), 9.67, places=4)
        self.assertAlmostEqual(sum(da.mapped('entries_hl')), 9.67, places=4)
        self.assertAlmostEqual(sum(da.mapped('exits_hl')), 0.0, places=4)
        self.assertAlmostEqual(sum(da.mapped('stock_closing_hl')), 9.67, places=4)
        expected = round(9.67 * DEGREE * RATE, 2)
        self.assertEqual(expected, 239.04)
        self.assertAlmostEqual(period.total_da_amount, expected, places=2)
        self.assertIn('A-001', period.loss_report)
        self.assertIn('✔', period.loss_report)
        self.assertNotIn('⚠', period.loss_report)

    def test_a_loss_after_bottling_all_moves(self):
        self._assert_scenario_a(self._scenario_a('all_moves'))

    def test_a_loss_after_bottling_bottling_only(self):
        self._assert_scenario_a(self._scenario_a('bottling_only'))

    # ── B : flux MRP (cuve → conditionnement → bouteilles) ─────────────
    def test_b_mrp_flow_lot_matched_by_name(self):
        """
        500 L cuve (lot X, produit vrac) suspensif → none, puis 1000 bouteilles
        de 0,5 L (lot X, produit bouteille : autre stock.lot, même nom)
        none → acquitté, puis 40 bouteilles (20 L) acquitté → perte.
        """
        lot_tank = self._lot(self.beer_bulk, 'X-2026-05')
        lot_bottle = self._lot(self.beer_bottle, 'X-2026-05')
        self.assertNotEqual(lot_tank, lot_bottle)
        self._move(self.beer_bulk, 500, self.loc_tank, self.loc_none, lot_tank)
        self._move(self.beer_bottle, 1000, self.loc_none, self.loc_paid, lot_bottle)
        self._move(self.beer_bottle, 40, self.loc_paid, self.loc_loss, lot_bottle,
                   when=datetime(2026, 5, 20, 9, 0))
        period = self._compute(self._period())

        hd = self._lines(period, 'suspensif')
        da = self._lines(period, 'acquitte')
        self.assertEqual(hd.lot_id, lot_tank)
        self.assertEqual(da.lot_id, lot_bottle)
        self.assertAlmostEqual(sum(hd.mapped('exits_hl')), 5.0, places=4)
        self.assertAlmostEqual(sum(hd.mapped('loss_hl')), 0.20, places=4)
        self.assertAlmostEqual(sum(da.mapped('entries_hl')), 4.80, places=4)
        self.assertAlmostEqual(sum(da.mapped('exits_hl')), 0.0, places=4)
        self.assertAlmostEqual(period.total_da_amount, round(4.8 * DEGREE * RATE, 2), places=2)
        self.assertNotIn('⚠', period.loss_report)

    def test_b_lot_name_does_not_match_other_category(self):
        """Le rapprochement par nom reste limité à la catégorie d'accise."""
        other_cat = self.category.copy({'name': 'Autre catégorie', 'degree_min': 0.0,
                                        'degree_max': 2.8})
        other = self.env['product.product'].create({
            'name': 'Panaché 50 cl', 'type': 'consu', 'is_storable': True,
            'tracking': 'lot', 'is_excise_product': True, 'alcohol_degree': 2.5,
            'excise_category_id': other_cat.id, 'volume_per_unit': 0.5,
        })
        lot_tank = self._lot(self.beer_bulk, 'Y-1')
        lot_other = self._lot(other, 'Y-1')
        self._move(self.beer_bulk, 500, self.loc_tank, self.loc_paid, lot_tank)
        self._move(other, 40, self.loc_paid, self.loc_loss, lot_other)
        period = self._compute(self._period())
        self.assertAlmostEqual(self._sum(period, 'suspensif', 'loss_hl'), 0.0, places=6)
        self.assertAlmostEqual(period.total_da_amount, round(5 * DEGREE * RATE, 2), places=2)
        self.assertIn('⚠', period.loss_report)

    # ── C : perte sur du stock acquitté d'une période précédente ───────
    def test_c_loss_previous_stock_all_moves(self):
        lot = self._lot(self.beer_bulk, 'C-001')
        self._move(self.beer_bulk, 33, self.loc_paid, self.loc_loss, lot)
        period = self._compute(self._period())

        self.assertFalse(self._lines(period, 'suspensif'))
        da = self._lines(period, 'acquitte')
        self.assertAlmostEqual(sum(da.mapped('exits_hl')), 0.33, places=4)
        self.assertAlmostEqual(sum(da.mapped('loss_hl')), 0.33, places=4)
        self.assertAlmostEqual(sum(da.mapped('net_exits_hl')), 0.0, places=4)
        self.assertAlmostEqual(period.total_da_amount, 0.0, places=2)
        self.assertIn('⚠', period.loss_report)
        self.assertIn('autres sorties', period.loss_report)

    def test_c_loss_previous_stock_bottling_only(self):
        lot = self._lot(self.beer_bulk, 'C-002')
        self._move(self.beer_bulk, 33, self.loc_paid, self.loc_loss, lot)
        period = self._compute(self._period('bottling_only'))

        self.assertEqual(period.state, 'computed')
        self.assertFalse(period.line_ids)
        self.assertIn('⚠', period.loss_report)
        self.assertIn('non comptés', period.loss_report)

    def test_c_opening_stock_from_previous_drm(self):
        """Avril embouteillé et validé, casse en mai : stock d'ouverture repris."""
        lot = self._lot(self.beer_bulk, 'C-003')
        self._move(self.beer_bulk, 100, self.loc_tank, self.loc_paid, lot,
                   when=datetime(2026, 4, 10, 9, 0))
        april = self._compute(self._period(date_from=datetime(2026, 4, 1).date(),
                                           date_to=datetime(2026, 4, 30).date()))
        april.action_validate()
        self._move(self.beer_bulk, 10, self.loc_paid, self.loc_loss, lot)
        may = self._compute(self._period())
        da = self._lines(may, 'acquitte')
        self.assertAlmostEqual(sum(da.mapped('stock_opening_hl')), 1.0, places=4)
        self.assertAlmostEqual(sum(da.mapped('stock_closing_hl')), 0.9, places=4)
        self.assertAlmostEqual(may.total_da_amount, 0.0, places=2)
        self.assertIn('⚠', may.loss_report)

    # ── D : perte depuis le suspensif ──────────────────────────────────
    def test_d_loss_from_suspensive_all_moves(self):
        lot = self._lot(self.beer_bulk, 'D-001')
        self._move(self.beer_bulk, 50, self.loc_tank, self.loc_loss, lot)
        period = self._compute(self._period())

        hd = self._lines(period, 'suspensif')
        self.assertAlmostEqual(sum(hd.mapped('exits_hl')), 0.5, places=4)
        self.assertAlmostEqual(sum(hd.mapped('loss_hl')), 0.5, places=4)
        self.assertAlmostEqual(sum(hd.mapped('da_amount')), 0.0, places=2)
        self.assertFalse(self._lines(period, 'acquitte'))
        self.assertIn('sortie sans paiement', period.loss_report)

    def test_d_loss_from_suspensive_bottling_only(self):
        lot = self._lot(self.beer_bulk, 'D-002')
        self._move(self.beer_bulk, 50, self.loc_tank, self.loc_loss, lot)
        period = self._compute(self._period('bottling_only'))

        self.assertEqual(period.state, 'computed')
        self.assertFalse(period.line_ids)
        self.assertAlmostEqual(period.total_da_amount, 0.0, places=2)

    # ── E : retour perte → zone ────────────────────────────────────────
    def test_e_return_cancels_loss_same_period(self):
        lot = self._lot(self.beer_bulk, 'E-001')
        self._move(self.beer_bulk, 1000, self.loc_tank, self.loc_paid, lot)
        self._move(self.beer_bulk, 33, self.loc_paid, self.loc_loss, lot,
                   when=datetime(2026, 5, 20, 9, 0))
        self._move(self.beer_bulk, 33, self.loc_loss, self.loc_paid, lot,
                   when=datetime(2026, 5, 21, 9, 0))
        period = self._compute(self._period())

        self.assertAlmostEqual(period.total_loss_hl, 0.0, places=6)
        self.assertAlmostEqual(self._sum(period, 'acquitte', 'entries_hl'), 10.0, places=4)
        self.assertAlmostEqual(period.total_da_amount, round(10 * DEGREE * RATE, 2), places=2)
        self.assertFalse(period.loss_report)

    def test_e_partial_return(self):
        lot = self._lot(self.beer_bulk, 'E-002')
        self._move(self.beer_bulk, 1000, self.loc_tank, self.loc_paid, lot)
        self._move(self.beer_bulk, 33, self.loc_paid, self.loc_loss, lot)
        self._move(self.beer_bulk, 13, self.loc_loss, self.loc_paid, lot)
        period = self._compute(self._period())
        self.assertAlmostEqual(self._sum(period, 'suspensif', 'loss_hl'), 0.20, places=4)
        self.assertAlmostEqual(self._sum(period, 'acquitte', 'entries_hl'), 9.80, places=4)

    def test_e_orphan_return_with_other_moves(self):
        lot = self._lot(self.beer_bulk, 'E-003')
        other = self._lot(self.beer_bulk, 'E-004')
        self._move(self.beer_bulk, 650, self.loc_tank, self.loc_paid, other)
        self._move(self.beer_bulk, 20, self.loc_loss, self.loc_paid, lot)
        period = self._compute(self._period())
        self.assertAlmostEqual(period.total_da_amount, 160.68, places=2)
        self.assertIn('⚠', period.loss_report)
        self.assertIn('E-003', period.loss_report)
        self.assertIn('Retour ignoré', period.loss_report)

    def test_e_orphan_return_alone_all_moves(self):
        """Seul mouvement du mois = retour orphelin : avertissement, pas d'erreur."""
        lot = self._lot(self.beer_bulk, 'E-005')
        self._move(self.beer_bulk, 20, self.loc_loss, self.loc_paid, lot)
        period = self._compute(self._period())
        self.assertEqual(period.state, 'computed')
        self.assertFalse(period.line_ids)
        self.assertIn('Retour ignoré', period.loss_report)

    # ── F : perte supérieure au volume embouteillé sur la période ──────
    def test_f_loss_exceeds_bottled_volume(self):
        lot = self._lot(self.beer_bulk, 'F-001')
        self._move(self.beer_bulk, 100, self.loc_tank, self.loc_paid, lot)
        self._move(self.beer_bulk, 130, self.loc_paid, self.loc_loss, lot,
                   when=datetime(2026, 5, 20, 9, 0))
        period = self._compute(self._period())

        hd = self._lines(period, 'suspensif')
        da = self._lines(period, 'acquitte')
        self.assertAlmostEqual(sum(hd.mapped('loss_hl')), 1.0, places=4)
        self.assertAlmostEqual(sum(hd.mapped('da_amount')), 0.0, places=2)
        self.assertAlmostEqual(sum(da.mapped('entries_hl')), 0.0, places=4)
        self.assertAlmostEqual(sum(da.mapped('exits_hl')), 0.30, places=4)
        self.assertAlmostEqual(sum(da.mapped('loss_hl')), 0.30, places=4)
        self.assertIn('✔', period.loss_report)
        self.assertIn('⚠', period.loss_report)

    # ── Rebut Odoo (stock.scrap) vers un emplacement « Pertes » ───────
    def test_scrap_of_bottled_lot(self):
        """Équivalent automatisé du test manuel : rebut d'un lot embouteillé."""
        lot_tank = self._lot(self.beer_bulk, 'S-001')
        lot_bottle = self._lot(self.beer_bottle, 'S-001')
        self._move(self.beer_bulk, 500, self.loc_tank, self.loc_none, lot_tank)
        self._move(self.beer_bottle, 1000, self.loc_none, self.loc_paid, lot_bottle)
        scrap = self.env['stock.scrap'].create({
            'product_id': self.beer_bottle.id,
            'lot_id': lot_bottle.id,
            'scrap_qty': 12,
            'location_id': self.loc_paid.id,
            'scrap_location_id': self.loc_loss.id,
            'company_id': self.company.id,
        })
        scrap.do_scrap()
        scrap.move_ids.write({'date': datetime(2026, 5, 20, 9, 0)})
        scrap.move_ids.move_line_ids.write({'date': datetime(2026, 5, 20, 9, 0)})
        period = self._compute(self._period())
        self.assertAlmostEqual(period.total_loss_hl, 0.06, places=4)
        self.assertAlmostEqual(self._sum(period, 'acquitte', 'entries_hl'), 4.94, places=4)
        self.assertAlmostEqual(period.total_da_amount, round(4.94 * DEGREE * RATE, 2), places=2)

    def test_loss_line_compute(self):
        """net_exits_hl et DA sur une ligne saisie à la main."""
        period = self._period()
        line = self.env['brewery.drm.line'].create({
            'period_id': period.id,
            'excise_category_id': self.category.id,
            'zone_type': 'suspensif',
            'exits_hl': 10.0,
            'loss_hl': 0.33,
            'avg_degree': DEGREE,
        })
        self.assertAlmostEqual(line.net_exits_hl, 9.67, places=4)
        self.assertAlmostEqual(line.da_base, 9.67 * DEGREE, places=4)
        self.assertAlmostEqual(line.da_amount, 239.04, places=2)
        self.assertAlmostEqual(line.stock_closing_hl, -10.0, places=4)


@tagged('post_install', '-at_install', 'brewery_drm')
class TestDrmOdoo19(BreweryDrmCommon):
    """Pièges Odoo 19 corrigés sur la branche."""

    def test_unique_period_per_company(self):
        """models.Constraint (Odoo 19) : une seule DRM par mois et par société."""
        self._period()
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'), \
                self.env.cr.savepoint():
            self._period()
            self.env.flush_all()

    def test_category_display_name(self):
        self.assertEqual(self.category.display_name,
                         'Bière > 2,8° petite brasserie (> 2.8°)')
