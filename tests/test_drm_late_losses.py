from datetime import date, datetime

from odoo.tests import tagged
from odoo.tools.safe_eval import safe_eval

from .common import BreweryDrmCommon, RATE

NOV_FROM = date(2026, 11, 1)
NOV_TO = date(2026, 11, 30)
DEC_FROM = date(2026, 12, 1)
DEC_TO = date(2026, 12, 31)
LOT = '112026A'


@tagged('post_install', '-at_install', 'brewery_drm')
class TestDrmLateLosses(BreweryDrmCommon):
    """Date de rattachement DRM, pertes saisies après la fin du mois, lots homonymes."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        unit = cls.env.ref('uom.product_uom_unit')
        common = {
            'type': 'consu',
            'is_storable': True,
            'tracking': 'lot',
            'is_excise_product': True,
            'alcohol_degree': 5.5,
            'excise_category_id': cls.category.id,
        }
        cls.tank55 = cls.env['product.product'].create(dict(
            common, name='Ambrée (cuve)', uom_id=cls.env.ref('uom.product_uom_litre').id))
        cls.bottle33 = cls.env['product.product'].create(dict(
            common, name='Ambrée 33 cl', uom_id=unit.id, volume_per_unit=0.33))
        cls.bottle50 = cls.env['product.product'].create(dict(
            common, name='Ambrée 50 cl', uom_id=unit.id, volume_per_unit=0.5))
        cls.keg30 = cls.env['product.product'].create(dict(
            common, name='Ambrée fût 30 L', uom_id=unit.id, volume_per_unit=30.0))
        cls.keg20 = cls.env['product.product'].create(dict(
            common, name='Ambrée fût 20 L', uom_id=unit.id, volume_per_unit=20.0))

    # ── Helpers ─────────────────────────────────────────────────────────
    def _november(self):
        return self._period(date_from=NOV_FROM, date_to=NOV_TO)

    def _wizard(self, period):
        return self.env['brewery.drm.compute.wizard'].create({'period_id': period.id})

    @staticmethod
    def _attach(move, drm_date):
        move.move_line_ids.brewery_drm_date = drm_date

    # ── Domaine de période ─────────────────────────────────────────────
    def test_period_domain(self):
        lot = self._lot(self.beer_bulk, 'DOM-1')
        nov_15 = self._move(self.beer_bulk, 10, self.loc_tank, self.loc_paid, lot,
                            when=datetime(2026, 11, 15, 10, 0))
        dec_4 = self._move(self.beer_bulk, 11, self.loc_tank, self.loc_paid, lot,
                           when=datetime(2026, 12, 4, 10, 0))
        dec_4_attached = self._move(self.beer_bulk, 12, self.loc_tank, self.loc_paid, lot,
                                    when=datetime(2026, 12, 4, 11, 0))
        self._attach(dec_4_attached, date(2026, 11, 30))
        nov_20_moved = self._move(self.beer_bulk, 13, self.loc_tank, self.loc_paid, lot,
                                  when=datetime(2026, 11, 20, 10, 0))
        self._attach(nov_20_moved, date(2026, 12, 2))
        last_second = self._move(self.beer_bulk, 14, self.loc_tank, self.loc_paid, lot,
                                 when=datetime(2026, 11, 30, 23, 59, 59))

        nov = self._wizard(self._november())._get_excise_moves()
        self.assertIn(nov_15.move_line_ids, nov)
        self.assertNotIn(dec_4.move_line_ids, nov)
        self.assertIn(dec_4_attached.move_line_ids, nov)
        self.assertNotIn(nov_20_moved.move_line_ids, nov)
        self.assertIn(last_second.move_line_ids, nov)

        # Décembre : symétrique, pas de double comptage
        dec = self._wizard(self._period(date_from=DEC_FROM, date_to=DEC_TO))._get_excise_moves()
        self.assertIn(dec_4.move_line_ids, dec)
        self.assertNotIn(dec_4_attached.move_line_ids, dec)
        self.assertIn(nov_20_moved.move_line_ids, dec)
        self.assertNotIn(nov_15.move_line_ids, dec)

    # ── Pertes saisies après la fin de la période ─────────────────────
    def test_late_loss_hint(self):
        lot = self._lot(self.beer_bulk, 'LATE-1')
        loss = self._move(self.beer_bulk, 30, self.loc_paid, self.loc_loss, lot,
                          when=datetime(2026, 12, 4, 10, 0))
        wizard = self._wizard(self._november())
        hints = wizard._late_loss_hints()
        self.assertEqual(len(hints), 1)
        self.assertTrue(hints[0].startswith('ℹ'))
        self.assertIn('LATE-1', hints[0])
        self.assertIn('0.3000 hl', hints[0])
        self.assertIn('04/12/2026', hints[0])
        self.assertIn('date de rattachement DRM', hints[0])

        self._attach(loss, date(2026, 11, 30))
        self.assertEqual(wizard._late_loss_hints(), [])

    def test_late_loss_hint_grouped_by_day_product_lot(self):
        lot = self._lot(self.beer_bulk, 'LATE-2')
        self._move(self.beer_bulk, 10, self.loc_paid, self.loc_loss, lot,
                   when=datetime(2026, 12, 4, 9, 0))
        self._move(self.beer_bulk, 20, self.loc_tank, self.loc_loss, lot,
                   when=datetime(2026, 12, 4, 15, 0))
        self._move(self.beer_bulk, 5, self.loc_paid, self.loc_loss, lot,
                   when=datetime(2026, 12, 5, 9, 0))
        hints = self._wizard(self._november())._late_loss_hints()
        self.assertEqual(len(hints), 2)
        self.assertIn('0.3000 hl', hints[0])
        self.assertIn('04/12/2026', hints[0])
        self.assertIn('05/12/2026', hints[1])

    def test_late_loss_hint_window(self):
        lot = self._lot(self.beer_bulk, 'LATE-3')
        # Au-delà de 45 jours après le 30/11 : pas de signalement
        self._move(self.beer_bulk, 30, self.loc_paid, self.loc_loss, lot,
                   when=datetime(2027, 1, 20, 10, 0))
        # Pas une perte (vers « none ») : pas de signalement
        self._move(self.beer_bulk, 30, self.loc_paid, self.loc_none, lot,
                   when=datetime(2026, 12, 4, 10, 0))
        self.assertEqual(self._wizard(self._november())._late_loss_hints(), [])

    # ── Lots homonymes : le lot exact est réduit en priorité ─────────
    def test_homonymous_lots_exact_lot_first(self):
        lot_tank = self._lot(self.tank55, LOT)
        lot_bottle = self._lot(self.bottle50, LOT)
        lot_keg30 = self._lot(self.keg30, LOT)
        lot_keg20 = self._lot(self.keg20, LOT)
        nov_10 = datetime(2026, 11, 10, 9, 0)
        self._move(self.tank55, 600, self.loc_tank, self.loc_none, lot_tank, when=nov_10)
        self._move(self.bottle50, 200, self.loc_none, self.loc_paid, lot_bottle, when=nov_10)
        self._move(self.keg30, 8, self.loc_none, self.loc_paid, lot_keg30, when=nov_10)
        self._move(self.keg20, 13, self.loc_none, self.loc_paid, lot_keg20, when=nov_10)
        self._move(self.keg30, 6, self.loc_paid, self.loc_loss, lot_keg30,
                   when=datetime(2026, 11, 20, 9, 0))
        period = self._compute(self._november())

        da = self._lines(period, 'acquitte')
        entries = {l.lot_id: l.entries_hl for l in da}
        self.assertAlmostEqual(entries[lot_keg30], 0.6, places=4)
        self.assertAlmostEqual(entries[lot_bottle], 1.0, places=4)
        self.assertAlmostEqual(entries[lot_keg20], 2.6, places=4)
        self.assertAlmostEqual(self._sum(period, 'suspensif', 'loss_hl'), 1.8, places=4)
        self.assertAlmostEqual(self._sum(period, 'suspensif', 'exits_hl'), 6.0, places=4)

    # ── Cas réel : 6 fûts du lot 112026A transférés le 4/12 ──────────
    def test_real_case_november_2026(self):
        lot_tank = self._lot(self.tank55, LOT)
        lot_keg = self._lot(self.keg30, LOT)
        lot_bottle = self._lot(self.bottle33, LOT)
        nov_10 = datetime(2026, 11, 10, 9, 0)
        self._move(self.tank55, 622.59, self.loc_tank, self.loc_none, lot_tank, when=nov_10)
        self._move(self.keg30, 10, self.loc_none, self.loc_paid, lot_keg, when=nov_10)
        self._move(self.bottle33, 977, self.loc_none, self.loc_paid, lot_bottle, when=nov_10)
        loss = self._move(self.keg30, 6, self.loc_paid, self.loc_loss, lot_keg,
                          when=datetime(2026, 12, 4, 10, 0))

        # Avant rattachement : la perte relève de décembre
        period = self._compute(self._november())
        self.assertAlmostEqual(period.total_loss_hl, 0.0, places=6)
        self.assertAlmostEqual(period.total_da_base, 6.2259 * 5.5, places=3)  # stocké à 4 déc.
        self.assertAlmostEqual(period.total_da_amount, 141.08, places=2)
        self.assertIn('ℹ Lot 112026A', period.loss_report)
        self.assertIn('04/12/2026', period.loss_report)
        keg_line = self._lines(period, 'acquitte').filtered(lambda l: l.lot_id == lot_keg)
        self.assertAlmostEqual(keg_line.entries_hl, 3.0, places=4)

        # Rattachement manuel au 30/11 puis recalcul
        self._attach(loss, date(2026, 11, 30))
        self._compute(period)
        self.assertAlmostEqual(period.total_loss_hl, 1.8, places=4)
        self.assertAlmostEqual(period.total_da_base, (6.2259 - 1.8) * 5.5, places=3)
        self.assertAlmostEqual(period.total_da_base, 24.3425, places=4)
        self.assertAlmostEqual(period.total_da_amount, round(24.3425 * RATE, 2), places=2)
        self.assertAlmostEqual(period.total_da_amount, 100.29, places=2)
        self.assertNotIn('ℹ', period.loss_report)
        keg_line = self._lines(period, 'acquitte').filtered(lambda l: l.lot_id == lot_keg)
        bottle_line = self._lines(period, 'acquitte').filtered(lambda l: l.lot_id == lot_bottle)
        self.assertAlmostEqual(keg_line.entries_hl, 1.2, places=4)
        self.assertAlmostEqual(bottle_line.entries_hl, 3.2241, places=4)

    # ── Menu « Pertes » ────────────────────────────────────────────────
    def test_loss_menu_lists_losses_only(self):
        lot = self._lot(self.beer_bulk, 'MENU-1')
        loss = self._move(self.beer_bulk, 30, self.loc_paid, self.loc_loss, lot)
        other = self._move(self.beer_bulk, 30, self.loc_tank, self.loc_paid, lot)
        action = self.env.ref('brewery_drm.action_brewery_drm_losses')
        view = self.env.ref('brewery_drm.view_stock_move_line_brewery_loss_list')
        self.env['stock.move.line'].get_views([(view.id, 'list')])
        found = self.env["stock.move.line"].search(safe_eval(action.domain))
        self.assertIn(loss.move_line_ids, found)
        self.assertNotIn(other.move_line_ids, found)
        # Seule la date de rattachement est modifiable : écriture sur un mouvement validé
        loss.move_line_ids.write({'brewery_drm_date': date(2026, 4, 30)})
        self.assertEqual(loss.move_line_ids.brewery_drm_date, date(2026, 4, 30))
