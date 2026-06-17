import base64
import io
from odoo import models, fields
from odoo.exceptions import UserError

try:
    import xlsxwriter
except ImportError:
    xlsxwriter = None


class BreweryDrmExcel(models.AbstractModel):
    """
    Export Excel DRM — 3 onglets :
        1. DRM_AAAA_MM   → Comptabilité matière (format douanes françaises / CIEL)
        2. Récapitulatif → Totaux DA par catégorie
        3. Lots          → Historique des mouvements par numéro de lot
                           Ex : lot 0000005 → Fermenteur 1 → 435 bouteilles 75cl + 980 bouteilles 33cl

    Structure conforme CIEL (douanes.gouv.fr) :
        Balance droits suspendus (HD) : fermenteurs — DA calculé sur sorties
        Balance droits acquittés (DA) : stock bouteilles — suivi uniquement
    """
    _name = 'brewery.drm.excel'
    _description = 'Export Excel DRM'

    def action_export(self, period):
        if xlsxwriter is None:
            raise UserError(
                'La bibliothèque xlsxwriter n\'est pas installée.\n'
                'Exécutez : pip install xlsxwriter --break-system-packages'
            )

        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})

        self._write_drm_sheet(workbook, period)
        self._write_recap_sheet(workbook, period)
        self._write_lots_sheet(workbook, period)

        workbook.close()
        output.seek(0)
        xlsx_data = output.read()

        attachment = self.env['ir.attachment'].create({
            'name': f'DRM_{period.date_from.strftime("%Y_%m")}.xlsx',
            'type': 'binary',
            'datas': base64.b64encode(xlsx_data),
            'res_model': 'brewery.drm.period',
            'res_id': period.id,
            'mimetype': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        })

        return {
            'type': 'ir.actions.act_url',
            'url': f'/web/content/{attachment.id}?download=true',
            'target': 'self',
        }

    # ─────────────────────────────────────────────────────────────────
    # FORMATS
    # ─────────────────────────────────────────────────────────────────
    def _get_formats(self, workbook):
        BLEU     = '#1D4E89'
        BLEU2    = '#2E75B6'
        JAUNE_BG = '#FFFCE8'
        VERT_BG  = '#F4FAF0'
        JAUNE_TX = '#7F6000'
        VERT_TX  = '#375623'
        GRIS     = '#F5F5F5'
        return {
            'title': workbook.add_format({'bold': True, 'font_size': 14,
                'font_color': BLEU, 'bottom': 2, 'bottom_color': BLEU}),
            'subtitle': workbook.add_format({'italic': True, 'font_size': 9,
                'font_color': '#666666'}),
            'header': workbook.add_format({'bold': True, 'font_size': 10,
                'bg_color': BLEU, 'font_color': '#FFFFFF', 'border': 1,
                'border_color': '#FFFFFF', 'text_wrap': True,
                'align': 'center', 'valign': 'vcenter'}),
            'header2': workbook.add_format({'bold': True, 'font_size': 10,
                'bg_color': BLEU2, 'font_color': '#FFFFFF', 'border': 1,
                'border_color': '#FFFFFF', 'text_wrap': True,
                'align': 'center', 'valign': 'vcenter'}),
            'text': workbook.add_format({'font_size': 10, 'border': 1,
                'border_color': '#D9D9D9', 'valign': 'vcenter'}),
            'text_bold': workbook.add_format({'font_size': 10, 'bold': True,
                'border': 1, 'border_color': '#D9D9D9', 'valign': 'vcenter'}),
            'number': workbook.add_format({'font_size': 10,
                'num_format': '#,##0.0000', 'border': 1,
                'border_color': '#D9D9D9', 'align': 'right'}),
            'number_eur': workbook.add_format({'font_size': 10,
                'num_format': '#,##0.00 €', 'border': 1,
                'border_color': '#D9D9D9', 'align': 'right'}),
            'number_bold': workbook.add_format({'bold': True, 'font_size': 10,
                'num_format': '#,##0.0000', 'border': 1,
                'border_color': '#D9D9D9', 'align': 'right', 'bg_color': '#EBF3FB'}),
            'total_eur': workbook.add_format({'bold': True, 'font_size': 11,
                'num_format': '#,##0.00 €', 'border': 2, 'border_color': BLEU,
                'align': 'right', 'bg_color': BLEU, 'font_color': '#FFFFFF'}),
            'zone_susp': workbook.add_format({'bold': True, 'font_size': 10,
                'bg_color': '#FFF2CC', 'font_color': JAUNE_TX, 'border': 1,
                'border_color': '#D9D9D9', 'align': 'center'}),
            'zone_acq': workbook.add_format({'bold': True, 'font_size': 10,
                'bg_color': '#E2EFDA', 'font_color': VERT_TX, 'border': 1,
                'border_color': '#D9D9D9', 'align': 'center'}),
            'num_susp': workbook.add_format({'font_size': 10,
                'num_format': '#,##0.0000', 'bg_color': JAUNE_BG, 'border': 1,
                'border_color': '#D9D9D9', 'align': 'right'}),
            'num_acq': workbook.add_format({'font_size': 10,
                'num_format': '#,##0.0000', 'bg_color': VERT_BG, 'border': 1,
                'border_color': '#D9D9D9', 'align': 'right'}),
            'eur_acq': workbook.add_format({'font_size': 10,
                'num_format': '#,##0.00 €', 'bg_color': VERT_BG, 'border': 1,
                'border_color': '#D9D9D9', 'align': 'right'}),
            'row_susp': workbook.add_format({'font_size': 10,
                'bg_color': JAUNE_BG, 'border': 1, 'border_color': '#D9D9D9'}),
            'row_acq': workbook.add_format({'font_size': 10,
                'bg_color': VERT_BG, 'border': 1, 'border_color': '#D9D9D9'}),
            # Formats onglet lots
            'lot_header': workbook.add_format({'bold': True, 'font_size': 10,
                'bg_color': '#4A235A', 'font_color': '#FFFFFF', 'border': 1,
                'border_color': '#FFFFFF', 'text_wrap': True,
                'align': 'center', 'valign': 'vcenter'}),
            'lot_ref': workbook.add_format({'bold': True, 'font_size': 10,
                'bg_color': '#D7BDE2', 'font_color': '#4A235A', 'border': 1,
                'border_color': '#D9D9D9'}),
            'lot_from': workbook.add_format({'font_size': 10,
                'bg_color': JAUNE_BG, 'border': 1, 'border_color': '#D9D9D9'}),
            'lot_to': workbook.add_format({'font_size': 10,
                'bg_color': VERT_BG, 'border': 1, 'border_color': '#D9D9D9'}),
            'lot_qty': workbook.add_format({'font_size': 10,
                'num_format': '#,##0.##', 'border': 1,
                'border_color': '#D9D9D9', 'align': 'right'}),
            'lot_date': workbook.add_format({'font_size': 10,
                'num_format': 'dd/mm/yyyy hh:mm', 'border': 1,
                'border_color': '#D9D9D9', 'align': 'center'}),
            'lot_total': workbook.add_format({'bold': True, 'font_size': 10,
                'bg_color': GRIS, 'border': 1, 'border_color': '#AAAAAA',
                'num_format': '#,##0.##', 'align': 'right'}),
            'lot_total_lbl': workbook.add_format({'bold': True, 'font_size': 10,
                'bg_color': GRIS, 'border': 1, 'border_color': '#AAAAAA',
                'italic': True}),
        }

    # ─────────────────────────────────────────────────────────────────
    # ONGLET 1 — COMPTABILITÉ MATIÈRE
    # ─────────────────────────────────────────────────────────────────
    def _write_drm_sheet(self, workbook, period):
        fmt = self._get_formats(workbook)
        month_label = period.date_from.strftime('%B %Y').capitalize()
        ws = workbook.add_worksheet(f'DRM_{period.date_from.strftime("%Y_%m")}')

        ws.set_column('A:A', 32)
        ws.set_column('B:B', 14)
        ws.set_column('C:C', 12)
        ws.set_column('D:G', 14)
        ws.set_column('H:H', 10)
        ws.set_column('I:I', 16)
        ws.set_column('J:J', 18)

        # En-tête
        ws.merge_range('A1:J1', f'COMPTABILITÉ MATIÈRE — {month_label}', fmt['title'])
        ws.write('A2', f'Société : {period.company_id.name}', fmt['subtitle'])
        ws.write('A3', f'Période : {period.date_from.strftime("%d/%m/%Y")} au {period.date_to.strftime("%d/%m/%Y")}', fmt['subtitle'])
        ws.write('A4', f'Référence DRM : {period.name}', fmt['subtitle'])
        ws.write('A5', '⚠ Les droits d\'accise (DA) sont calculés sur les SORTIES en droits suspendus (mise à la consommation).', fmt['subtitle'])

        headers = [
            'Catégorie d\'accise', 'Code NC', 'Zone douanière',
            'Stock\nouverture (HL)', 'Entrées\n(HL)', 'Sorties\n(HL)',
            'Stock\nclôture (HL)', 'Degré\nmoyen (°)',
            'Base DA\n(HL × degré)', 'DA dû\n(€)',
        ]
        ws.set_row(6, 42)
        for col, h in enumerate(headers):
            ws.write(6, col, h, fmt['header'])

        zone_labels = {'suspensif': 'Droits suspendus (HD)', 'acquitte': 'Droits acquittés (DA)'}
        row = 7
        sorted_lines = period.line_ids.sorted(
            key=lambda l: (l.excise_category_id.degree_min, l.zone_type)
        )

        for line in sorted_lines:
            is_susp = line.zone_type == 'suspensif'
            fmt_row = fmt['row_susp'] if is_susp else fmt['row_acq']
            fmt_num = fmt['num_susp'] if is_susp else fmt['num_acq']
            fmt_zone = fmt['zone_susp'] if is_susp else fmt['zone_acq']

            ws.write(row, 0, line.excise_category_id.name or '', fmt_row)
            ws.write(row, 1, line.excise_category_id.code_nc or '', fmt_row)
            ws.write(row, 2, zone_labels.get(line.zone_type, ''), fmt_zone)
            ws.write(row, 3, line.stock_opening_hl, fmt_num)
            ws.write(row, 4, line.entries_hl, fmt_num)
            ws.write(row, 5, line.exits_hl, fmt_num)
            ws.write(row, 6, line.stock_closing_hl, fmt_num)
            ws.write(row, 7, line.avg_degree if line.avg_degree else '', fmt_num)
            ws.write(row, 8, line.da_base if line.da_base else '', fmt_num)
            ws.write(row, 9, line.da_amount if line.da_amount else '',
                     fmt['eur_acq'] if not is_susp else fmt_row)
            row += 1

        # Totaux
        ws.set_row(row, 22)
        ws.write(row, 0, 'TOTAL', fmt['text_bold'])
        for c in range(1, 7):
            ws.write_blank(row, c, None, fmt['number_bold'])
        ws.write_blank(row, 7, None, fmt['number_bold'])
        ws.write(row, 8, period.total_da_base if hasattr(period, 'total_da_base') else '', fmt['number_bold'])
        ws.write(row, 9, period.total_da_amount, fmt['total_eur'])

        row += 2
        ws.write(row, 0,
            f'Exporté le {fields.Datetime.now().strftime("%d/%m/%Y à %H:%M")} — '
            f'{sum(period.line_ids.mapped("move_count"))} mouvements pris en compte — '
            'À saisir sur CIEL (pro.douane.gouv.fr)', fmt['subtitle'])

        ws.freeze_panes(7, 0)

    # ─────────────────────────────────────────────────────────────────
    # ONGLET 2 — RÉCAPITULATIF DA
    # ─────────────────────────────────────────────────────────────────
    def _write_recap_sheet(self, workbook, period):
        fmt = self._get_formats(workbook)
        ws = workbook.add_worksheet('Récapitulatif DA')
        month_label = period.date_from.strftime('%B %Y').capitalize()

        ws.set_column('A:A', 32)
        ws.set_column('B:B', 14)
        ws.set_column('C:F', 16)

        ws.write('A1', f'Récapitulatif droits d\'accise — {month_label}', fmt['title'])
        ws.write('A2', f'Formule : DA (€) = HL × degré × taux (€/hl/degré)', fmt['subtitle'])
        ws.write('A3', f'Source taux : arrêté annuel douane.gouv.fr — Catégorie petites brasseries ≤ 200 000 hl', fmt['subtitle'])

        headers = ['Catégorie', 'Code NC', 'Sorties susp. (HL)',
                   'Degré moyen (°)', 'Base (HL × °)', 'Taux (€/hl/°)', 'DA dû (€)']
        ws.set_row(4, 32)
        for col, h in enumerate(headers):
            ws.write(4, col, h, fmt['header'])

        by_cat = {}
        for line in period.line_ids.filtered(lambda l: l.zone_type == 'suspensif' and l.da_amount):
            cat = line.excise_category_id
            if cat.id not in by_cat:
                by_cat[cat.id] = {
                    'name': cat.name, 'code_nc': cat.code_nc or '',
                    'rate': cat.rate_per_hl_degree,
                    'exits': 0.0, 'avg_degree': 0.0,
                    'da_base': 0.0, 'da': 0.0,
                }
            by_cat[cat.id]['exits'] += line.exits_hl
            by_cat[cat.id]['da_base'] += line.da_base
            by_cat[cat.id]['da'] += line.da_amount

        row = 5
        for data in by_cat.values():
            avg_deg = data['da_base'] / data['exits'] if data['exits'] else 0
            ws.write(row, 0, data['name'], fmt['text'])
            ws.write(row, 1, data['code_nc'], fmt['text'])
            ws.write(row, 2, data['exits'], fmt['number'])
            ws.write(row, 3, avg_deg, fmt['number'])
            ws.write(row, 4, data['da_base'], fmt['number'])
            ws.write(row, 5, data['rate'], fmt['number'])
            ws.write(row, 6, data['da'], fmt['number_eur'])
            row += 1

        ws.write(row, 0, 'TOTAL DA DÛ CE MOIS', fmt['text_bold'])
        for c in range(1, 6):
            ws.write_blank(row, c, None, fmt['number_bold'])
        ws.write(row, 6, period.total_da_amount, fmt['total_eur'])

        row += 2
        ws.merge_range(row, 0, row, 6,
            '⚠ Ce document est un export de gestion. '
            'La DRM officielle doit être saisie sur le portail CIEL (pro.douane.gouv.fr) '
            'au plus tard le 10 du mois suivant.',
            fmt['subtitle'])

    # ─────────────────────────────────────────────────────────────────
    # ONGLET 3 — TRAÇABILITÉ DES LOTS
    # ─────────────────────────────────────────────────────────────────
    def _write_lots_sheet(self, workbook, period):
        """
        Historique des mouvements par numéro de lot sur la période.

        Pour chaque lot : on liste chronologiquement tous les stock.move.line
        impliquant ce lot, avec les emplacements source/destination, la quantité
        et l'unité. En bas de chaque lot, un sous-total par produit destination.

        Exemple :
            Lot 0000005
            ├─ 07/05 Fermenteur 1 → Production        650,00 L   (Brassin de blonde)
            ├─ 07/05 Production   → Stock PF           650,00 L   (Brassin de blonde prêt)
            ├─ 07/05 Production   → Stock PF           435,00 U   (Bière Blonde 75 cl)
            ├─ 07/05 Production   → Stock PF           980,00 U   (Bière Blonde 33 cl)
            └─ Sous-total : 435 × Bière Blonde 75 cl = 326,25 L | 980 × Bière Blonde 33 cl = 323,40 L
        """
        fmt = self._get_formats(workbook)
        ws = workbook.add_worksheet('Traçabilité lots')
        month_label = period.date_from.strftime('%B %Y').capitalize()

        ws.set_column('A:A', 14)   # N° lot
        ws.set_column('B:B', 22)   # Produit
        ws.set_column('C:C', 24)   # Emplacement source
        ws.set_column('D:D', 24)   # Emplacement destination
        ws.set_column('E:E', 16)   # Date
        ws.set_column('F:F', 12)   # Quantité
        ws.set_column('G:G', 10)   # Unité
        ws.set_column('H:H', 22)   # Référence opération

        ws.write('A1', f'Traçabilité des lots — {month_label}', fmt['title'])
        ws.write('A2', f'Période : {period.date_from.strftime("%d/%m/%Y")} au {period.date_to.strftime("%d/%m/%Y")}', fmt['subtitle'])
        ws.write('A3', 'Tous les mouvements de lots sur les produits accisables et leurs composants.', fmt['subtitle'])

        headers = ['N° Lot', 'Produit', 'Depuis', 'Vers', 'Date', 'Quantité', 'Unité', 'Référence']
        ws.set_row(4, 32)
        for col, h in enumerate(headers):
            ws.write(4, col, h, fmt['lot_header'])

        # Récupérer TOUS les mouvements de la période avec un numéro de lot
        # (pas seulement les produits accisables — on veut tracer le parcours complet)
        domain = [
            ('state', '=', 'done'),
            ('date', '>=', fields.Datetime.from_string(str(period.date_from))),
            ('date', '<=', fields.Datetime.from_string(str(period.date_to) + ' 23:59:59')),
            ('lot_id', '!=', False),
        ]
        all_smls = self.env['stock.move.line'].search(domain, order='lot_id, date asc')

        if not all_smls:
            ws.write(6, 0, 'Aucun mouvement avec numéro de lot trouvé sur cette période.', fmt['subtitle'])
            return

        # Regrouper par lot
        lots = {}
        for sml in all_smls:
            lot_name = sml.lot_id.name
            if lot_name not in lots:
                lots[lot_name] = []
            lots[lot_name].append(sml)

        row = 5
        for lot_name, smls in sorted(lots.items()):
            # En-tête du lot
            ws.merge_range(row, 0, row, 7, f'Lot n° {lot_name}', fmt['lot_ref'])
            row += 1

            # Mouvements du lot
            totals_by_product = {}  # Pour le sous-total
            for sml in smls:
                product_name = sml.product_id.display_name
                src = sml.location_id.complete_name or sml.location_id.name
                dst = sml.location_dest_id.complete_name or sml.location_dest_id.name
                qty = sml.quantity
                uom = sml.product_uom_id.name if sml.product_uom_id else ''
                ref = sml.move_id.reference or sml.move_id.origin or ''

                # Colorer selon la zone de destination
                dst_zone = sml.location_dest_id.excise_zone
                fmt_row_src = fmt['lot_from'] if sml.location_id.excise_zone == 'suspensif' else fmt['text']
                fmt_row_dst = fmt['lot_to'] if dst_zone in ('suspensif', 'acquitte') else fmt['text']

                ws.write(row, 0, '', fmt['text'])
                ws.write(row, 1, product_name, fmt['text'])
                ws.write(row, 2, src, fmt_row_src)
                ws.write(row, 3, dst, fmt_row_dst)
                ws.write(row, 4, sml.date.replace(tzinfo=None), fmt['lot_date'])
                ws.write(row, 5, qty, fmt['lot_qty'])
                ws.write(row, 6, uom, fmt['text'])
                ws.write(row, 7, ref, fmt['text'])

                # Accumuler pour le sous-total
                key = (product_name, uom)
                totals_by_product[key] = totals_by_product.get(key, 0.0) + qty

                row += 1

            # Sous-total du lot
            summary_parts = []
            for (prod, uom), qty in sorted(totals_by_product.items()):
                if qty == int(qty):
                    summary_parts.append(f'{int(qty)} × {prod} ({uom})')
                else:
                    summary_parts.append(f'{qty:.2f} × {prod} ({uom})')

            summary_text = '  |  '.join(summary_parts)
            ws.merge_range(row, 0, row, 5, f'  ↳ Total lot {lot_name} : {summary_text}', fmt['lot_total_lbl'])
            ws.write_blank(row, 6, None, fmt['lot_total'])
            ws.write_blank(row, 7, None, fmt['lot_total'])
            row += 2  # Ligne vide entre les lots

        ws.freeze_panes(5, 0)
