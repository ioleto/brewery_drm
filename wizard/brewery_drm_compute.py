from collections import defaultdict
from odoo import api, fields, models
from odoo.exceptions import UserError


class BreweryDrmComputeWizard(models.TransientModel):
    """
    Wizard de calcul automatique des lignes DRM.

    Agrégation par (catégorie_accise, zone_type, lot_id) :
    une ligne DRM = un lot dans une zone douanière.
    Le degré est repris depuis la fiche produit du lot.

    Conversion en HL :
        - Produit en Litres  : HL = qty / 100
        - Produit en Unités  : HL = qty × volume_per_unit / 100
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

        accounting_method = period.company_id.brewery_drm_accounting_method or 'all_moves'
        
        if not moves:
            if accounting_method == 'bottling_only':
                # En mode "embouteillage uniquement", une DRM vide est normal
                # (aucun embouteillage ce mois-ci)
                period.write({'state': 'computed'})
                return {
                    'type': 'ir.actions.act_window',
                    'res_model': 'brewery.drm.period',
                    'res_id': period.id,
                    'view_mode': 'form',
                    'target': 'current',
                }
            else:
                raise UserError(
                    'Aucun mouvement de stock trouvé pour des produits accisables '
                    f'entre le {period.date_from} et le {period.date_to}.\n\n'
                    'Vérifiez que :\n'
                    '• Les produits ont le champ "Soumis aux accises" coché\n'
                    '• Les emplacements ont une "Zone douanière" configurée\n'
                    '• Les ordres de fabrication/transferts sont bien validés'
                )

        aggregated = self._aggregate_moves(moves)
        
        # Après filtrage selon la méthode comptable, vérifier si des lignes existent
        if not aggregated:
            if accounting_method == 'bottling_only':
                # Aucun embouteillage ce mois-ci : comportement normal
                period.write({'state': 'computed'})
                return {
                    'type': 'ir.actions.act_window',
                    'res_model': 'brewery.drm.period',
                    'res_id': period.id,
                    'view_mode': 'form',
                    'target': 'current',
                }
            else:
                raise UserError(
                    'Aucun mouvement accisable comptabilisable n\'a été trouvé '
                    f'entre le {period.date_from} et le {period.date_to}.\n\n'
                    'Vérifiez que :\n'
                    '• Les produits ont le champ "Soumis aux accises" coché\n'
                    '• Les emplacements ont une "Zone douanière" configurée\n'
                    '• Les ordres de fabrication/transferts sont bien validés'
                )
        
        opening_stocks = self._get_opening_stocks(period)

        lines_to_create = []
        for (category_id, zone_type, lot_id), data in aggregated.items():
            key_open = (category_id, zone_type, lot_id)
            opening = opening_stocks.get(key_open, 0.0)
            lines_to_create.append({
                'period_id': period.id,
                'excise_category_id': category_id,
                'zone_type': zone_type,
                'lot_id': lot_id or False,
                'stock_opening_hl': opening,
                'entries_hl': data['entries_hl'],
                'exits_hl': data['exits_hl'],
                'avg_degree': data['degree'],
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
        """Convertit qty en HL selon l'unité du produit."""
        qty = sml.quantity
        vol = sml.product_id.product_tmpl_id.volume_per_unit
        if vol and vol > 0:
            return qty * vol / 100.0
        return qty / 100.0

    def _aggregate_moves(self, move_lines):
        """
        Agrège par (category_id, zone_type, lot_id).
        Le degré est repris depuis le produit (identique pour tous les
        mouvements d'un même lot du même produit).

        La méthode comptable détermine quels mouvements sont comptabilisés :
        - 'all_moves' : tous les transferts entre zones (défaut)
        - 'bottling_only' : uniquement embouteillage (suspensif → acquitte)
        """
        aggregated = defaultdict(lambda: {
            'entries_hl': 0.0,
            'exits_hl': 0.0,
            'degree': 0.0,
            'move_count': 0,
        })

        accounting_method = self.period_id.company_id.brewery_drm_accounting_method or 'all_moves'

        for sml in move_lines:
            src_zone = sml.location_id.excise_zone
            dst_zone = sml.location_dest_id.excise_zone
            product = sml.product_id
            category_id = product.excise_category_id.id
            lot_id = sml.lot_id.id if sml.lot_id else False
            qty_hl = self._qty_to_hl(sml)
            degree = product.alcohol_degree

            def _add(zone, is_entry):
                k = (category_id, zone, lot_id)
                aggregated[k]['degree'] = degree  # fixe par produit
                aggregated[k]['move_count'] += 1
                if is_entry:
                    aggregated[k]['entries_hl'] += qty_hl
                else:
                    aggregated[k]['exits_hl'] += qty_hl

            # ── Logique de comptabilisation selon la méthode ────────────
            if accounting_method == 'bottling_only':
                # Mode "Uniquement embouteillage" :
                # Ne compter QUE les transferts du suspensif vers acquitté
                if src_zone == 'suspensif' and dst_zone == 'acquitte':
                    _add('suspensif', False)
                    _add('acquitte', True)
                # Les autres mouvements sont complètement ignorés
                # (y compris les brassins none→suspensif, sorties hors DA, etc.)
            else:
                # Mode "Tous les mouvements" (all_moves) : comportement originel
                if src_zone == 'none' and dst_zone == 'suspensif':
                    _add('suspensif', True)
                elif src_zone == 'suspensif' and dst_zone == 'none':
                    _add('suspensif', False)
                elif src_zone == 'suspensif' and dst_zone == 'acquitte':
                    _add('suspensif', False)
                    _add('acquitte', True)
                elif src_zone == 'none' and dst_zone == 'acquitte':
                    _add('acquitte', True)
                elif src_zone == 'acquitte' and dst_zone == 'none':
                    _add('acquitte', False)
                elif src_zone == 'acquitte' and dst_zone == 'suspensif':
                    _add('acquitte', False)
                    _add('suspensif', True)
                # Transferts internes : ignorés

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
            (l.excise_category_id.id, l.zone_type, l.lot_id.id if l.lot_id else False):
            l.stock_closing_hl
            for l in previous.line_ids
        }
