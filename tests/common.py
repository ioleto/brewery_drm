from datetime import date, datetime

from odoo import Command
from odoo.tests.common import TransactionCase

# Période de test : mai 2026. Les mouvements sont datés au 15 mai.
PERIOD_FROM = date(2026, 5, 1)
PERIOD_TO = date(2026, 5, 31)
MOVE_DATE = datetime(2026, 5, 15, 10, 0, 0)

RATE = 4.12     # €/hl/degré (petites brasseries)
DEGREE = 6.0


class BreweryDrmCommon(TransactionCase):
    """
    Jeu de données commun : une catégorie d'accise à 4,12 €/hl/degré,
    une bière vrac en litres (cuve) et une bière en bouteilles de 0,5 L,
    toutes deux à 6°, suivies par lot.

    Emplacements :
        Fermenteur        → suspensif (HD)
        Conditionnement   → none  (étape MRP intermédiaire)
        Stock bouteilles  → acquitte (DA)
        Casse             → perte (usage « inventaire », comme un rebut)
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.write({
            # Numéro fictif au format XSD (2 lettres + 11 alphanumériques)
            'numero_agrement_accise': 'FR00012345678',
            'brewery_drm_accounting_method': 'all_moves',
        })
        cls.category = cls.env['brewery.excise.category'].create({
            'name': 'Bière > 2,8° petite brasserie',
            'degree_min': 2.8,
            'rate_per_hl_degree': RATE,
            'libelle_fiscal_dti': 'BIERE_SUP_2_8_PETITE_BRASSERIE_200000',
        })
        common = {
            'type': 'consu',
            'is_storable': True,
            'tracking': 'lot',
            'is_excise_product': True,
            'alcohol_degree': DEGREE,
            'excise_category_id': cls.category.id,
        }
        cls.beer_bulk = cls.env['product.product'].create(dict(
            common, name='Blonde (cuve)',
            uom_id=cls.env.ref('uom.product_uom_litre').id,
        ))
        cls.beer_bottle = cls.env['product.product'].create(dict(
            common, name='Blonde 50 cl',
            uom_id=cls.env.ref('uom.product_uom_unit').id,
            volume_per_unit=0.5,
        ))

        warehouse = cls.env['stock.warehouse'].search(
            [('company_id', '=', cls.company.id)], limit=1)
        parent = warehouse.lot_stock_id
        Location = cls.env['stock.location']
        cls.loc_tank = Location.create({
            'name': 'Fermenteur', 'location_id': parent.id,
            'usage': 'internal', 'excise_zone': 'suspensif'})
        cls.loc_none = Location.create({
            'name': 'Conditionnement', 'location_id': parent.id,
            'usage': 'internal', 'excise_zone': 'none'})
        cls.loc_paid = Location.create({
            'name': 'Stock bouteilles', 'location_id': parent.id,
            'usage': 'internal', 'excise_zone': 'acquitte'})
        cls.loc_loss = Location.create({
            'name': 'Casse', 'usage': 'inventory',
            'company_id': cls.company.id, 'excise_zone': 'perte'})

    # ── Helpers ─────────────────────────────────────────────────────────
    def _lot(self, product, name):
        return self.env['stock.lot'].create({
            'name': name, 'product_id': product.id, 'company_id': self.company.id})

    def _move(self, product, qty, src, dst, lot, when=MOVE_DATE):
        """Crée et valide un mouvement de `qty` (unité du produit), daté `when`."""
        if src.usage == 'internal':
            # Approvisionne la source pour éviter un stock négatif
            # (sans créer de mouvement : n'impacte pas la DRM).
            self.env['stock.quant']._update_available_quantity(
                product, src, qty, lot_id=lot)
        move = self.env['stock.move'].create({
            'product_id': product.id,
            'product_uom': product.uom_id.id,
            'product_uom_qty': qty,
            'location_id': src.id,
            'location_dest_id': dst.id,
            'company_id': self.company.id,
        })
        move._action_confirm()
        move.move_line_ids.unlink()
        move.write({'move_line_ids': [Command.create({
            'product_id': product.id,
            'product_uom_id': product.uom_id.id,
            'lot_id': lot.id,
            'quantity': qty,
            'location_id': src.id,
            'location_dest_id': dst.id,
        })]})
        move.picked = True
        move._action_done()
        self.assertEqual(move.state, 'done')
        move.write({'date': when})
        move.move_line_ids.write({'date': when})
        return move

    def _period(self, method='all_moves', date_from=PERIOD_FROM, date_to=PERIOD_TO):
        self.company.brewery_drm_accounting_method = method
        return self.env['brewery.drm.period'].create({
            'date_from': date_from,
            'date_to': date_to,
            'company_id': self.company.id,
        })

    def _compute(self, period):
        wizard = self.env['brewery.drm.compute.wizard'].create({'period_id': period.id})
        wizard.action_compute()
        return period

    @staticmethod
    def _lines(period, zone):
        return period.line_ids.filtered(lambda l: l.zone_type == zone)

    def _sum(self, period, zone, field):
        return sum(self._lines(period, zone).mapped(field))
