from collections import defaultdict
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError

# Seuil sous lequel un volume (HL) est considéré comme nul.
EPS = 1e-9

# Fenêtre (jours après la fin de période) pour signaler une perte saisie
# après la clôture du mois.
LATE_LOSS_DAYS = 45


class BreweryDrmComputeWizard(models.TransientModel):
    """
    Wizard de calcul automatique des lignes DRM.

    Agrégation par (catégorie_accise, zone_type, lot_id) :
    une ligne DRM = un lot dans une zone douanière.
    Le degré est repris depuis la fiche produit du lot.

    Conversion en HL :
        - Produit en Litres  : HL = qty / 100
        - Produit en Unités  : HL = qty × volume_per_unit / 100

    Pertes : un mouvement vers un emplacement de zone « perte » retire le
    volume de la base taxable (voir _apply_losses).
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
        period.loss_report = False
        moves = self._get_excise_moves()

        accounting_method = period.company_id.brewery_drm_accounting_method or 'all_moves'
        
        if not moves:
            hints = self._late_loss_hints()
            if accounting_method == 'bottling_only' or hints:
                # En mode "embouteillage uniquement", une DRM vide est normal
                # (aucun embouteillage ce mois-ci). Les pertes saisies après
                # la fin du mois restent signalées.
                period.write({'state': 'computed',
                              'loss_report': '\n'.join(hints) or False})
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

        aggregated, report_lines = self._aggregate_moves(moves)
        report_lines = report_lines + self._late_loss_hints()
        loss_report = '\n'.join(report_lines) or False

        # Après filtrage selon la méthode comptable, vérifier si des lignes existent
        if not aggregated:
            # Des avertissements de pertes (retour orphelin, perte ignorée…)
            # doivent rester visibles : on ne lève pas d'erreur dans ce cas.
            if accounting_method == 'bottling_only' or report_lines:
                # Aucun embouteillage ce mois-ci : comportement normal
                period.write({'state': 'computed', 'loss_report': loss_report})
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
            # Ligne sans aucun volume (ex. entrée entièrement annulée par une perte)
            if (abs(opening) < EPS and abs(data['entries_hl']) < EPS
                    and abs(data['exits_hl']) < EPS):
                continue
            lines_to_create.append({
                'period_id': period.id,
                'excise_category_id': category_id,
                'zone_type': zone_type,
                'lot_id': lot_id or False,
                'stock_opening_hl': opening,
                'entries_hl': data['entries_hl'],
                'exits_hl': data['exits_hl'],
                'loss_hl': data['loss_hl'],
                'avg_degree': data['degree'],
                'move_count': data['move_count'],
            })

        self.env['brewery.drm.line'].create(lines_to_create)
        period.write({'state': 'computed', 'loss_report': loss_report})

        return {
            'type': 'ir.actions.act_window',
            'res_model': 'brewery.drm.period',
            'res_id': period.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def _period_bounds(self):
        """Bornes datetime (incluses) de la période : du 1er à 00:00:00 au dernier jour à 23:59:59."""
        period = self.period_id
        dt_from = fields.Datetime.from_string(str(period.date_from))
        dt_to = fields.Datetime.from_string(str(period.date_to) + ' 23:59:59')
        return dt_from, dt_to

    def _get_excise_moves(self):
        """
        Mouvements de la période : date de rattachement DRM dans la période,
        ou, à défaut de date de rattachement, date réelle dans la période.
        """
        period = self.period_id
        dt_from, dt_to = self._period_bounds()
        domain = [
            ('state', '=', 'done'),
            '|',
            '&', ('brewery_drm_date', '>=', period.date_from),
                 ('brewery_drm_date', '<=', period.date_to),
            '&', ('brewery_drm_date', '=', False),
                 '&', ('date', '>=', dt_from), ('date', '<=', dt_to),
            ('product_id.is_excise_product', '=', True),
            ('product_id.excise_category_id', '!=', False),
            '|',
            ('location_id.excise_zone', 'in', ['suspensif', 'acquitte']),
            ('location_dest_id.excise_zone', 'in', ['suspensif', 'acquitte']),
        ]
        return self.env['stock.move.line'].search(domain)

    def _late_loss_hints(self):
        """
        Pertes saisies APRÈS la fin de la période (jusqu'à LATE_LOSS_DAYS
        jours) et sans date de rattachement DRM : elles relèvent de la DRM
        de leur mois réel. On les signale seulement ; le rattachement à
        cette période reste un choix manuel de l'utilisateur.
        """
        _dt_from, dt_to = self._period_bounds()
        smls = self.env['stock.move.line'].search([
            ('state', '=', 'done'),
            ('brewery_drm_date', '=', False),
            ('date', '>', dt_to),
            ('date', '<=', dt_to + timedelta(days=LATE_LOSS_DAYS)),
            ('product_id.is_excise_product', '=', True),
            ('product_id.excise_category_id', '!=', False),
            ('location_dest_id.excise_zone', '=', 'perte'),
            ('location_id.excise_zone', 'in', ['suspensif', 'acquitte']),
        ], order='date, id')

        grouped = defaultdict(float)
        for sml in smls:
            day = fields.Datetime.context_timestamp(self, sml.date).date()
            grouped[(day, sml.product_id, sml.lot_id)] += self._qty_to_hl(sml)

        hints = []
        for (day, product, lot), qty_hl in grouped.items():
            hints.append(
                f'ℹ Lot {lot.name or "sans lot"} ({product.display_name}) : '
                f'{self._fmt_hl(qty_hl)} transférés vers « Pertes » le '
                f'{day.strftime("%d/%m/%Y")}, après la fin de la période : non comptés '
                f'dans cette DRM. Pour les rattacher, renseigne leur date de rattachement '
                f'DRM dans Inventaire → Douanes / DRM → Pertes, puis recalcule.')
        return hints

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

        Les mouvements depuis/vers un emplacement « perte » ne sont pas
        agrégés ici : ils sont cumulés puis appliqués par _apply_losses.

        Retourne (aggregated, report_lines).
        """
        aggregated = defaultdict(lambda: {
            'entries_hl': 0.0,
            'exits_hl': 0.0,
            'loss_hl': 0.0,
            'degree': 0.0,
            'move_count': 0,
        })
        # Pertes cumulées par (catégorie, zone d'origine, lot) :
        # + zone → pertes, − retour pertes → zone
        loss_totals = defaultdict(lambda: {'qty': 0.0, 'degree': 0.0, 'count': 0})
        lot_names = {}
        cat_names = {}

        accounting_method = self.period_id.company_id.brewery_drm_accounting_method or 'all_moves'

        for sml in move_lines:
            src_zone = sml.location_id.excise_zone
            dst_zone = sml.location_dest_id.excise_zone
            product = sml.product_id
            category_id = product.excise_category_id.id
            lot_id = sml.lot_id.id if sml.lot_id else False
            qty_hl = self._qty_to_hl(sml)
            degree = product.alcohol_degree
            lot_names[lot_id] = sml.lot_id.name if sml.lot_id else False
            cat_names[category_id] = product.excise_category_id.name

            # ── Pertes (casse, destruction) ─────────────────────────────
            if src_zone == 'perte' or dst_zone == 'perte':
                if dst_zone == 'perte' and src_zone in ('suspensif', 'acquitte'):
                    sign, zone = 1.0, src_zone
                elif src_zone == 'perte' and dst_zone in ('suspensif', 'acquitte'):
                    sign, zone = -1.0, dst_zone   # retour de pertes (correction)
                else:
                    continue                      # hors zone accise : ignoré
                info = loss_totals[(category_id, zone, lot_id)]
                info['qty'] += sign * qty_hl
                info['degree'] = degree
                info['count'] += 1
                continue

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

        report_lines = self._apply_losses(
            aggregated, loss_totals, lot_names, cat_names, accounting_method)
        return aggregated, report_lines

    @staticmethod
    def _lot_group(lot_names, lot_id):
        """
        Clé de rapprochement d'un lot. Dans Odoo un lot est propre à un
        produit : la bière en cuve et les bouteilles d'un même brassin ont
        des enregistrements différents mais le même nom. On rapproche donc
        par nom de lot (à défaut, par identifiant).
        """
        return lot_names.get(lot_id) or lot_id

    @staticmethod
    def _fmt_hl(value):
        return f'{value:.4f} hl'

    def _apply_losses(self, aggregated, loss_totals, lot_names, cat_names, method):
        """
        Applique les pertes aux volumes agrégés et retourne les lignes du
        compte rendu.

        • Perte depuis le suspensif (mode « tous mouvements ») : sortie du HD
          comptée en perte → exclue de la base taxable.

        • Perte depuis le stock acquitté : si le même lot a été sorti du
          suspensif ET entré en acquitté sur la période, le volume perdu est
          retiré de la base taxable (HD) et de l'entrée en DA : les droits
          correspondants disparaissent de la DRM. Le reliquat (stock déjà
          acquitté avant la période) est déclaré en « autres sorties » DA :
          les droits d'une période précédente ne sont PAS annulés → signalé.
        """
        report = []
        ordered = sorted(
            loss_totals.items(), key=lambda kv: 0 if kv[0][1] == 'suspensif' else 1)

        for (cat_id, zone, lot_id), info in ordered:
            qty = info['qty']
            lot_label = lot_names.get(lot_id) or 'sans lot'
            cat_label = cat_names.get(cat_id) or ''
            where = f'Lot {lot_label} ({cat_label})'

            if qty < -EPS:
                report.append(
                    f'⚠ {where} : {self._fmt_hl(-qty)} sortis de « Pertes » vers le stock '
                    f'sans perte correspondante sur cette période. Retour ignoré : '
                    f'à vérifier si la perte date d\'une période déjà déclarée.')
                continue
            if qty <= EPS:
                continue  # perte annulée par un retour sur la même période

            # ── Perte depuis le suspensif ───────────────────────────────
            if zone == 'suspensif':
                if method == 'bottling_only':
                    continue  # le suspensif n'est comptabilisé qu'à l'embouteillage
                k = (cat_id, 'suspensif', lot_id)
                aggregated[k]['degree'] = info['degree']
                aggregated[k]['move_count'] += info['count']
                aggregated[k]['exits_hl'] += qty
                aggregated[k]['loss_hl'] += qty
                report.append(
                    f'✔ {where} : {self._fmt_hl(qty)} perdus en droits suspendus, '
                    f'déclarés en sortie sans paiement (aucun droit).')
                continue

            # ── Perte depuis le stock acquitté ──────────────────────────
            group = self._lot_group(lot_names, lot_id)
            hd_keys = [k for k in aggregated
                       if k[0] == cat_id and k[1] == 'suspensif'
                       and self._lot_group(lot_names, k[2]) == group]
            da_keys = [k for k in aggregated
                       if k[0] == cat_id and k[1] == 'acquitte'
                       and self._lot_group(lot_names, k[2]) == group]
            # Plusieurs produits peuvent porter le même nom de lot (cuve,
            # bouteilles, fûts) : on réduit en priorité le lot exact.
            hd_keys.sort(key=lambda k: k[2] != lot_id)
            da_keys.sort(key=lambda k: k[2] != lot_id)
            hd_avail = sum(max(aggregated[k]['exits_hl'] - aggregated[k]['loss_hl'], 0.0)
                           for k in hd_keys)
            da_avail = sum(aggregated[k]['entries_hl'] for k in da_keys)
            netted = max(min(qty, hd_avail, da_avail), 0.0)

            if netted > EPS:
                remaining = netted
                for k in hd_keys:
                    taxable = max(aggregated[k]['exits_hl'] - aggregated[k]['loss_hl'], 0.0)
                    take = min(remaining, taxable)
                    aggregated[k]['loss_hl'] += take
                    remaining -= take
                remaining = netted
                for k in da_keys:
                    take = min(remaining, aggregated[k]['entries_hl'])
                    aggregated[k]['entries_hl'] -= take
                    if abs(aggregated[k]['entries_hl']) < EPS:
                        aggregated[k]['entries_hl'] = 0.0
                    remaining -= take
                report.append(
                    f'✔ {where} : {self._fmt_hl(netted)} perdus après leur sortie du '
                    f'suspensif : retirés de la base taxable, droits supprimés de cette DRM.')

            residual = qty - netted
            if residual > EPS:
                if method == 'all_moves':
                    k = (cat_id, 'acquitte', lot_id)
                    aggregated[k]['degree'] = info['degree']
                    aggregated[k]['move_count'] += info['count']
                    aggregated[k]['exits_hl'] += residual
                    aggregated[k]['loss_hl'] += residual
                    counted = 'déclarés en « autres sorties » (DA)'
                else:
                    counted = 'non comptés (mode embouteillage uniquement)'
                report.append(
                    f'⚠ {where} : {self._fmt_hl(residual)} perdus sur du stock déjà en droits '
                    f'acquittés avant cette période, {counted}. Les droits ont été payés '
                    f'lors d\'une DRM précédente : cette DRM ne les annule pas. À voir avec '
                    f'votre service des douanes (remboursement éventuel).')

        return report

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
