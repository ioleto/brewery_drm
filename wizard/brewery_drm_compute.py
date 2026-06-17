from collections import defaultdict
from odoo import api, fields, models
from odoo.exceptions import UserError


class BreweryDrmComputeWizard(models.TransientModel):
    """
    Wizard de calcul automatique des lignes DRM.

    Conversion des quantités en HL :
    ─────────────────────────────────
    - Produits en Litres  : qty_hl = qty / 100
    - Produits en Unités  : qty_hl = qty × volume_per_unit / 100
      (volume_per_unit défini sur la fiche produit, ex : 0.33 pour une 33 cl)

    VAP calculé sur les sorties du suspensif :
    ──────────────────────────────────────────
    Pour une brasserie payant les droits acquittés à l'embouteillage,
    le DA est dû quand la bière quitte le fermenteur (suspensif → production).
    La zone acquittée (Stock PF bouteilles) est suivie en stock uniquement.

    Classification des mouvements :
    ────────────────────────────────
        src=none       → dst=suspensif  : Entrée suspensif (brassage → fermenteur)
        src=suspensif  → dst=none       : Sortie suspensif → production (MISE À CONSO)
        src=suspensif  → dst=acquitte   : Mise à conso directe (rare)
        src=none       → dst=acquitte   : Entrée acquitté (bouteilles → Stock PF)
        src=acquitte   → dst=none       : Sortie acquitté (vente / consommation)
        src=suspensif  → dst=suspensif  : Transfert interne → ignoré
        src=acquitte   → dst=acquitte   : Transfert interne → ignoré
    """
    _name = 'brewery.drm.compute.wizard'
    _description = 'Wizard calcul DRM'

    period_id = fields.Many2one(
        comodel_name='brewery.drm.period',
        string='Période DRM',
        required=True,
        readonly=True,
    )
    date_from = fields.Date(related='period_id.date_from', readonly=True)
    date_to = fields.Date(related='period_id.date_to', readonly=True)

    include_internal_transfers = fields.Boolean(
        string='Inclure les transferts internes dans les notes',
        default=False,
    )

    def action_compute(self):
        self.ensure_one()
        period = self.period_id

        if period.state not in ('draft', 'computed'):
            raise UserError('La période doit être en brouillon ou calculé.')

        period.line_ids.unlink()
        moves = self._get_excise_moves()

        if not moves:
            raise UserError(
                'Aucun mouvement de stock trouvé pour des produits accisables '
                f'entre le {period.date_from} et le {period.date_to}.\n\n'
                'Vérifiez que :\n'
                '• Les produits ont le champ "Soumis aux accises" coché\n'
                '• Les emplacements ont une "Zone douanière" configurée\n'
                '• Les ordres de fabrication/transferts sont bien validés'
            )

        aggregated = self._aggregate_moves(moves)
        opening_stocks = self._get_opening_stocks(period)

        lines_to_create = []
        for (category_id, zone_type), data in aggregated.items():
            opening = opening_stocks.get((category_id, zone_type), 0.0)
            avg_degree = (
                data['degree_weighted_sum'] / data['exits_hl']
                if data['exits_hl'] else 0.0
            )
            lines_to_create.append({
                'period_id': period.id,
                'excise_category_id': category_id,
                'zone_type': zone_type,
                'stock_opening_hl': opening,
                'entries_hl': data['entries_hl'],
                'exits_hl': data['exits_hl'],
                'avg_degree': avg_degree,
                'move_count': data['move_count'],
            })

        self.env['brewery.drm.line'].create(lines_to_create)
        period.write({'state': 'computed'})

        return {
            'type': 'ir.actions.act_window',
            'res_model': 'brewery.drm.period',
            'res_id': period.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def _get_excise_moves(self):
        period = self.period_id
        domain = [
            ('state', '=', 'done'),
            ('date', '>=', fields.Datetime.from_string(str(period.date_from))),
            ('date', '<=', fields.Datetime.from_string(str(period.date_to) + ' 23:59:59')),
            ('product_id.is_excise_product', '=', True),
            ('product_id.excise_category_id', '!=', False),
            '|',
            ('location_id.excise_zone', 'in', ['suspensif', 'acquitte']),
            ('location_dest_id.excise_zone', 'in', ['suspensif', 'acquitte']),
        ]
        return self.env['stock.move.line'].search(domain)

    def _qty_to_hl(self, sml):
        """
        Convertit la quantité d'un stock.move.line en hectolitres.

        - Si le produit a volume_per_unit > 0 : produit en Unités (bouteilles)
          → HL = qty × volume_per_unit / 100
        - Sinon : produit supposé en Litres
          → HL = qty / 100
        """
        qty = sml.quantity
        product = sml.product_id
        vol_per_unit = product.product_tmpl_id.volume_per_unit
        if vol_per_unit > 0:
            return qty * vol_per_unit / 100.0
        else:
            return qty / 100.0

    def _aggregate_moves(self, move_lines):
        aggregated = defaultdict(lambda: {
            'entries_hl': 0.0,
            'exits_hl': 0.0,
            'degree_weighted_sum': 0.0,
            'move_count': 0,
        })

        for sml in move_lines:
            src_zone = sml.location_id.excise_zone
            dst_zone = sml.location_dest_id.excise_zone
            product = sml.product_id
            category_id = product.excise_category_id.id
            qty_hl = self._qty_to_hl(sml)
            degree = product.alcohol_degree

            if src_zone == 'none' and dst_zone == 'suspensif':
                # Entrée en suspensif (brassage terminé → fermenteur)
                key = (category_id, 'suspensif')
                aggregated[key]['entries_hl'] += qty_hl
                aggregated[key]['move_count'] += 1

            elif src_zone == 'suspensif' and dst_zone == 'none':
                # MISE À CONSOMMATION : sortie fermenteur → production/embouteillage
                # C'est ici que le DA est dû
                key = (category_id, 'suspensif')
                aggregated[key]['exits_hl'] += qty_hl
                aggregated[key]['degree_weighted_sum'] += qty_hl * degree
                aggregated[key]['move_count'] += 1

            elif src_zone == 'suspensif' and dst_zone == 'acquitte':
                # Mise à conso directe suspensif → acquitté (sans passer par production)
                key_susp = (category_id, 'suspensif')
                aggregated[key_susp]['exits_hl'] += qty_hl
                aggregated[key_susp]['degree_weighted_sum'] += qty_hl * degree
                aggregated[key_susp]['move_count'] += 1
                key_acq = (category_id, 'acquitte')
                aggregated[key_acq]['entries_hl'] += qty_hl
                aggregated[key_acq]['move_count'] += 1

            elif src_zone == 'none' and dst_zone == 'acquitte':
                # Entrée en acquitté (bouteilles finies → Stock PF)
                key = (category_id, 'acquitte')
                aggregated[key]['entries_hl'] += qty_hl
                aggregated[key]['move_count'] += 1

            elif src_zone == 'acquitte' and dst_zone == 'none':
                # Sortie acquitté (vente, sortie stock PF)
                key = (category_id, 'acquitte')
                aggregated[key]['exits_hl'] += qty_hl
                aggregated[key]['degree_weighted_sum'] += qty_hl * degree
                aggregated[key]['move_count'] += 1

            elif src_zone == 'acquitte' and dst_zone == 'suspensif':
                # Retour en suspensif (cas exceptionnel)
                key_acq = (category_id, 'acquitte')
                aggregated[key_acq]['exits_hl'] += qty_hl
                aggregated[key_acq]['move_count'] += 1
                key_susp = (category_id, 'suspensif')
                aggregated[key_susp]['entries_hl'] += qty_hl
                aggregated[key_susp]['move_count'] += 1

            # Transferts internes (suspensif↔suspensif, acquitté↔acquitté) : ignorés

        return aggregated

    def _get_opening_stocks(self, period):
        previous = self.env['brewery.drm.period'].search([
            ('date_to', '<', period.date_from),
            ('company_id', '=', period.company_id.id),
            ('state', 'in', ('validated', 'exported')),
        ], order='date_to desc', limit=1)

        if not previous:
            return {}

        return {
            (line.excise_category_id.id, line.zone_type): line.stock_closing_hl
            for line in previous.line_ids
        }
