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
        1. DRM_AAAA_MM   → Deux tableaux séparés HD / DA, une ligne par lot
        2. Récapitulatif → Totaux DA par catégorie
        3. Lots          → Traçabilité des mouvements par lot
    """
    _name = 'brewery.drm.excel'
    _description = 'Export Excel DRM'

    def action_export(self, period):
        if xlsxwriter is None:
            raise UserError(
                'xlsxwriter non installé.\n'
                'pip install xlsxwriter --break-system-packages'
            )
        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})
        self._write_drm_sheet(workbook, period)
        self._write_recap_sheet(workbook, period)
        self._write_lots_sheet(workbook, period)
        workbook.close()
        output.seek(0)

        att = self.env['ir.attachment'].create({
            'name': f'DRM_{period.date_from.strftime("%Y_%m")}.xlsx',
            'type': 'binary',
            'datas': base64.b64encode(output.read()),
            'res_model': 'brewery.drm.period',
            'res_id': period.id,
            'mimetype': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        })
        return {'type': 'ir.actions.act_url',
                'url': f'/web/content/{att.id}?download=true',
                'target': 'self'}

    # ─────────────────────────────────────────────────────────────────
    def _get_formats(self, workbook):
        BLEU, BLEU2 = '#1D4E89', '#2E75B6'
        ROUGE       = '#C0392B'
        VERT_BG     = '#F4FAF0'
        JAUNE_BG    = '#FFFCE8'
        JAUNE_TX    = '#7F6000'
        VERT_TX     = '#375623'
        return {
            'title':      workbook.add_format({'bold':True,'font_size':14,'font_color':BLEU,'bottom':2,'bottom_color':BLEU}),
            'header_doc': workbook.add_format({'bold':True,'font_size':10,'font_color':BLEU}),
            'label':      workbook.add_format({'italic':True,'font_size':9,'font_color':'#555555'}),
            'value':      workbook.add_format({'bold':True,'font_size':10}),
            'subtitle':   workbook.add_format({'italic':True,'font_size':9,'font_color':'#666666'}),
            # En-têtes tableaux
            'h_hd':   workbook.add_format({'bold':True,'font_size':10,'bg_color':'#FFF2CC','font_color':JAUNE_TX,'border':1,'border_color':'#E0D090','text_wrap':True,'align':'center','valign':'vcenter'}),
            'h_da':   workbook.add_format({'bold':True,'font_size':10,'bg_color':'#E2EFDA','font_color':VERT_TX,'border':1,'border_color':'#B0D095','text_wrap':True,'align':'center','valign':'vcenter'}),
            'section_hd': workbook.add_format({'bold':True,'font_size':12,'bg_color':'#FFF2CC','font_color':JAUNE_TX,'bottom':2,'bottom_color':'#C0A800','left':3,'left_color':'#C0A800'}),
            'section_da': workbook.add_format({'bold':True,'font_size':12,'bg_color':'#E2EFDA','font_color':VERT_TX,'bottom':2,'bottom_color':'#5A9030','left':3,'left_color':'#5A9030'}),
            # Cellules données HD
            'c_hd':   workbook.add_format({'font_size':10,'bg_color':JAUNE_BG,'border':1,'border_color':'#E8E0C0','valign':'vcenter'}),
            'n_hd':   workbook.add_format({'font_size':10,'num_format':'#,##0.0000','bg_color':JAUNE_BG,'border':1,'border_color':'#E8E0C0','align':'right'}),
            'eur_hd': workbook.add_format({'font_size':10,'num_format':'#,##0.00 €','bg_color':JAUNE_BG,'border':1,'border_color':'#E8E0C0','align':'right'}),
            # Cellules données DA
            'c_da':   workbook.add_format({'font_size':10,'bg_color':VERT_BG,'border':1,'border_color':'#C0DCA0','valign':'vcenter'}),
            'n_da':   workbook.add_format({'font_size':10,'num_format':'#,##0.0000','bg_color':VERT_BG,'border':1,'border_color':'#C0DCA0','align':'right'}),
            'eur_da': workbook.add_format({'font_size':10,'num_format':'#,##0.00 €','bg_color':VERT_BG,'border':1,'border_color':'#C0DCA0','align':'right'}),
            # Totaux
            'tot_hd': workbook.add_format({'bold':True,'font_size':10,'num_format':'#,##0.0000','bg_color':'#FFE090','border':1,'border_color':'#C0A800','align':'right'}),
            'tot_lbl_hd': workbook.add_format({'bold':True,'font_size':10,'bg_color':'#FFE090','border':1,'border_color':'#C0A800'}),
            'tot_eur_hd': workbook.add_format({'bold':True,'font_size':11,'num_format':'#,##0.00 €','bg_color':'#C0A800','font_color':'#FFFFFF','border':2,'border_color':'#907800','align':'right'}),
            'tot_da': workbook.add_format({'bold':True,'font_size':10,'num_format':'#,##0.0000','bg_color':'#B8D8A0','border':1,'border_color':'#5A9030','align':'right'}),
            'tot_lbl_da': workbook.add_format({'bold':True,'font_size':10,'bg_color':'#B8D8A0','border':1,'border_color':'#5A9030'}),
            'tot_eur_da': workbook.add_format({'bold':True,'font_size':11,'num_format':'#,##0.00 €','bg_color':'#1D4E89','font_color':'#FFFFFF','border':2,'border_color':'#1D4E89','align':'right'}),
            # Recap
            'h_recap': workbook.add_format({'bold':True,'font_size':10,'bg_color':BLEU,'font_color':'#FFFFFF','border':1,'border_color':'#FFFFFF','text_wrap':True,'align':'center','valign':'vcenter'}),
            'c_recap': workbook.add_format({'font_size':10,'border':1,'border_color':'#D9D9D9','valign':'vcenter'}),
            'n_recap': workbook.add_format({'font_size':10,'num_format':'#,##0.0000','border':1,'border_color':'#D9D9D9','align':'right'}),
            'e_recap': workbook.add_format({'font_size':10,'num_format':'#,##0.00 €','border':1,'border_color':'#D9D9D9','align':'right'}),
            'grand_total': workbook.add_format({'bold':True,'font_size':12,'num_format':'#,##0.00 €','bg_color':BLEU,'font_color':'#FFFFFF','border':2,'border_color':BLEU2,'align':'right'}),
            'grand_lbl':   workbook.add_format({'bold':True,'font_size':12,'bg_color':BLEU,'font_color':'#FFFFFF','border':2,'border_color':BLEU2}),
            # Lots
            'h_lot':  workbook.add_format({'bold':True,'font_size':10,'bg_color':'#4A235A','font_color':'#FFFFFF','border':1,'border_color':'#FFFFFF','text_wrap':True,'align':'center','valign':'vcenter'}),
            'lot_ref':workbook.add_format({'bold':True,'font_size':10,'bg_color':'#D7BDE2','font_color':'#4A235A','border':1,'border_color':'#D9D9D9'}),
            'c_lot':  workbook.add_format({'font_size':10,'border':1,'border_color':'#D9D9D9','valign':'vcenter'}),
            'n_lot':  workbook.add_format({'font_size':10,'num_format':'#,##0.##','border':1,'border_color':'#D9D9D9','align':'right'}),
            'd_lot':  workbook.add_format({'font_size':10,'num_format':'dd/mm/yyyy hh:mm','border':1,'border_color':'#D9D9D9','align':'center'}),
        }

    # ─────────────────────────────────────────────────────────────────
    def _write_doc_header(self, ws, fmt, period, row_start=0):
        """
        Bloc d'en-tête document : société, entrepôt, adresse, n° agrément, période.
        Retourne le numéro de la prochaine ligne disponible.
        """
        company = period.company_id
        wh = period.warehouse_id
        month_label = period.date_from.strftime('%B %Y').capitalize()

        ws.merge_range(row_start, 0, row_start, 11,
            f'COMPTABILITÉ MATIÈRE — DÉCLARATION RÉCAPITULATIVE MENSUELLE — {month_label}',
            fmt['title'])

        row = row_start + 1
        # Colonne gauche : société + entrepôt
        ws.write(row,   0, 'Société :', fmt['label'])
        ws.write(row,   1, company.name, fmt['value'])
        ws.write(row+1, 0, 'Entrepôt :', fmt['label'])
        ws.write(row+1, 1, wh.name if wh else '—', fmt['value'])

        # Adresse de l'entrepôt
        if wh and wh.partner_id:
            p = wh.partner_id
            addr_parts = [x for x in [
                p.street, p.street2,
                f'{p.zip or ""} {p.city or ""}'.strip(),
                p.country_id.name if p.country_id else ''
            ] if x]
            ws.write(row+2, 0, 'Adresse :', fmt['label'])
            ws.write(row+2, 1, ', '.join(addr_parts), fmt['value'])
        else:
            # Fallback sur l'adresse société
            p = company.partner_id
            addr_parts = [x for x in [p.street, f'{p.zip or ""} {p.city or ""}'.strip()] if x]
            ws.write(row+2, 0, 'Adresse :', fmt['label'])
            ws.write(row+2, 1, ', '.join(addr_parts), fmt['value'])

        # Colonne droite : agrément + période + référence
        ws.write(row,   6, 'N° agrément accise :', fmt['label'])
        ws.write(row,   7, company.numero_agrement_accise or '⚠ Non renseigné', fmt['value'])
        ws.write(row+1, 6, 'Période :', fmt['label'])
        ws.write(row+1, 7,
            f'{period.date_from.strftime("%d/%m/%Y")} → {period.date_to.strftime("%d/%m/%Y")}',
            fmt['value'])
        ws.write(row+2, 6, 'Référence DRM :', fmt['label'])
        ws.write(row+2, 7, period.name, fmt['value'])

        return row + 4  # première ligne disponible après le bloc

    def _write_table_hd(self, ws, fmt, period, start_row):
        """Tableau Droits Suspendus — une ligne par lot."""
        ws.merge_range(start_row, 0, start_row, 11,
            '🟡  DROITS SUSPENDUS (HD) — Fermenteurs / Tanks',
            fmt['section_hd'])
        row = start_row + 1

        headers = [
            'N° Lot', 'Produit', 'Catégorie d\'accise',
            'Stock ouv. (HL)', 'Entrées (HL)', 'Sorties (HL)',
            'Dont pertes (HL)', 'Stock clôt. (HL)', 'Degré (°)',
            'Base DA\n(HL × °)', 'Taux\n(€/hl/°)', 'DA dû (€)',
        ]
        ws.set_row(row, 36)
        for col, h in enumerate(headers):
            ws.write(row, col, h, fmt['h_hd'])
        row += 1

        hd_lines = period.line_ids.filtered(
            lambda l: l.zone_type == 'suspensif'
        ).sorted(lambda l: (
            l.excise_category_id.degree_min,
            l.lot_id.name or '',
        ))

        for line in hd_lines:
            cat = line.excise_category_id
            ws.write(row, 0, line.lot_id.name if line.lot_id else '—', fmt['c_hd'])
            ws.write(row, 1, line.lot_id.product_id.name if line.lot_id else (line.excise_category_id.name or ''), fmt['c_hd'])
            ws.write(row, 2, cat.name or '', fmt['c_hd'])
            ws.write(row, 3, line.stock_opening_hl, fmt['n_hd'])
            ws.write(row, 4, line.entries_hl, fmt['n_hd'])
            ws.write(row, 5, line.exits_hl, fmt['n_hd'])
            ws.write(row, 6, line.loss_hl if line.loss_hl else '', fmt['n_hd'])
            ws.write(row, 7, line.stock_closing_hl, fmt['n_hd'])
            ws.write(row, 8, line.avg_degree if line.avg_degree else '', fmt['n_hd'])
            ws.write(row, 9, line.da_base if line.da_base else '', fmt['n_hd'])
            ws.write(row, 10, cat.rate_per_hl_degree if line.da_base else '', fmt['n_hd'])
            ws.write(row, 11, line.da_amount if line.da_amount else '', fmt['eur_hd'])
            row += 1

        # Totaux HD
        ws.write(row, 0, 'TOTAL DROITS SUSPENDUS', fmt['tot_lbl_hd'])
        for c in range(1, 4):
            ws.write_blank(row, c, None, fmt['tot_lbl_hd'])
        ws.write(row, 4, sum(hd_lines.mapped('entries_hl')), fmt['tot_hd'])
        ws.write(row, 5, sum(hd_lines.mapped('exits_hl')), fmt['tot_hd'])
        ws.write(row, 6, sum(hd_lines.mapped('loss_hl')), fmt['tot_hd'])
        ws.write(row, 7, sum(hd_lines.mapped('stock_closing_hl')), fmt['tot_hd'])
        ws.write_blank(row, 8, None, fmt['tot_hd'])
        ws.write(row, 9, sum(hd_lines.mapped('da_base')), fmt['tot_hd'])
        ws.write_blank(row, 10, None, fmt['tot_hd'])
        ws.write(row, 11, sum(hd_lines.mapped('da_amount')), fmt['tot_eur_hd'])
        return row + 2

    def _write_table_da(self, ws, fmt, period, start_row):
        """Tableau Droits Acquittés — une ligne par lot."""
        ws.merge_range(start_row, 0, start_row, 11,
            '🟢  DROITS ACQUITTÉS (DA) — Stock bouteilles / fûts',
            fmt['section_da'])
        row = start_row + 1

        headers = [
            'N° Lot', 'Produit', 'Catégorie d\'accise',
            'Stock ouv. (HL)', 'Entrées (HL)', 'Sorties (HL)',
            'Dont pertes (HL)', 'Stock clôt. (HL)', 'Degré (°)',
            '—', '—', '—',
        ]
        ws.set_row(row, 36)
        for col, h in enumerate(headers):
            ws.write(row, col, h, fmt['h_da'])
        row += 1

        da_lines = period.line_ids.filtered(
            lambda l: l.zone_type == 'acquitte'
        ).sorted(lambda l: (
            l.excise_category_id.degree_min,
            l.lot_id.name or '',
        ))

        for line in da_lines:
            cat = line.excise_category_id
            ws.write(row, 0, line.lot_id.name if line.lot_id else '—', fmt['c_da'])
            ws.write(row, 1, line.lot_id.product_id.name if line.lot_id else (cat.name or ''), fmt['c_da'])
            ws.write(row, 2, cat.name or '', fmt['c_da'])
            ws.write(row, 3, line.stock_opening_hl, fmt['n_da'])
            ws.write(row, 4, line.entries_hl, fmt['n_da'])
            ws.write(row, 5, line.exits_hl, fmt['n_da'])
            ws.write(row, 6, line.loss_hl if line.loss_hl else '', fmt['n_da'])
            ws.write(row, 7, line.stock_closing_hl, fmt['n_da'])
            ws.write(row, 8, line.avg_degree if line.avg_degree else '', fmt['n_da'])
            ws.write(row, 9, '(pas de DA)', fmt['c_da'])
            ws.write_blank(row, 10, None, fmt['c_da'])
            ws.write_blank(row, 11, None, fmt['c_da'])
            row += 1

        # Totaux DA
        ws.write(row, 0, 'TOTAL DROITS ACQUITTÉS', fmt['tot_lbl_da'])
        for c in range(1, 4):
            ws.write_blank(row, c, None, fmt['tot_lbl_da'])
        ws.write(row, 4, sum(da_lines.mapped('entries_hl')), fmt['tot_da'])
        ws.write(row, 5, sum(da_lines.mapped('exits_hl')), fmt['tot_da'])
        ws.write(row, 6, sum(da_lines.mapped('loss_hl')), fmt['tot_da'])
        ws.write(row, 7, sum(da_lines.mapped('stock_closing_hl')), fmt['tot_da'])
        for c in range(8, 12):
            ws.write_blank(row, c, None, fmt['tot_da'])
        return row + 2

    def _write_drm_sheet(self, workbook, period):
        fmt = self._get_formats(workbook)
        ws = workbook.add_worksheet(f'DRM_{period.date_from.strftime("%Y_%m")}')

        ws.set_column('A:A', 14)   # Lot
        ws.set_column('B:B', 22)   # Produit
        ws.set_column('C:C', 28)   # Catégorie
        ws.set_column('D:I', 13)   # Volumes + pertes + degré
        ws.set_column('J:J', 14)   # Base DA
        ws.set_column('K:K', 12)   # Taux
        ws.set_column('L:L', 14)   # DA dû

        # Bloc en-tête
        next_row = self._write_doc_header(ws, fmt, period, row_start=0)

        # Tableau HD
        next_row = self._write_table_hd(ws, fmt, period, next_row)

        # Tableau DA
        next_row = self._write_table_da(ws, fmt, period, next_row)

        # Grand total global
        ws.write(next_row, 10, 'TOTAL DA DÛ (mois) :', fmt['grand_lbl'])
        ws.write(next_row, 11, period.total_da_amount, fmt['grand_total'])
        next_row += 2

        # Pertes : compte rendu du calcul (volumes retirés de la base taxable)
        if period.loss_report:
            ws.write(next_row, 0, 'PERTES (casse, destruction)', fmt['header_doc'])
            next_row += 1
            for text in period.loss_report.split('\n'):
                ws.write(next_row, 0, text, fmt['subtitle'])
                next_row += 1
            next_row += 1

        ws.write(next_row, 0,
            f'Exporté le {fields.Datetime.now().strftime("%d/%m/%Y à %H:%M")} — '
            f'{sum(period.line_ids.mapped("move_count"))} mouvements — '
            'À saisir sur CIEL (pro.douane.gouv.fr)',
            fmt['subtitle'])

        ws.freeze_panes(5, 0)

    # ─────────────────────────────────────────────────────────────────
    def _write_recap_sheet(self, workbook, period):
        fmt = self._get_formats(workbook)
        ws = workbook.add_worksheet('Récapitulatif DA')
        month_label = period.date_from.strftime('%B %Y').capitalize()

        ws.set_column('A:A', 32)
        ws.set_column('B:G', 16)

        next_row = self._write_doc_header(ws, fmt, period, row_start=0)

        headers = ['Catégorie', 'Sorties taxées HD (HL)', 'Pertes (HL)', 'Degré (°)',
                   'Base (HL×°)', 'Taux (€/hl/°)', 'DA dû (€)']
        ws.set_row(next_row, 30)
        for col, h in enumerate(headers):
            ws.write(next_row, col, h, fmt['h_recap'])
        row = next_row + 1

        by_cat = {}
        for line in period.line_ids.filtered(
                lambda l: l.zone_type == 'suspensif' and (l.da_amount or l.loss_hl)):
            cat = line.excise_category_id
            if cat.id not in by_cat:
                by_cat[cat.id] = {'name': cat.name, 'rate': cat.rate_per_hl_degree,
                                   'exits': 0.0, 'loss': 0.0, 'base': 0.0, 'da': 0.0}
            by_cat[cat.id]['exits'] += line.net_exits_hl
            by_cat[cat.id]['loss'] += line.loss_hl
            by_cat[cat.id]['base'] += line.da_base
            by_cat[cat.id]['da'] += line.da_amount

        for data in by_cat.values():
            avg_deg = data['base'] / data['exits'] if data['exits'] else 0
            ws.write(row, 0, data['name'], fmt['c_recap'])
            ws.write(row, 1, data['exits'], fmt['n_recap'])
            ws.write(row, 2, data['loss'], fmt['n_recap'])
            ws.write(row, 3, avg_deg, fmt['n_recap'])
            ws.write(row, 4, data['base'], fmt['n_recap'])
            ws.write(row, 5, data['rate'], fmt['n_recap'])
            ws.write(row, 6, data['da'], fmt['e_recap'])
            row += 1

        ws.write(row, 0, 'TOTAL DA DÛ CE MOIS', fmt['grand_lbl'])
        for c in range(1, 6):
            ws.write_blank(row, c, None, fmt['grand_lbl'])
        ws.write(row, 6, period.total_da_amount, fmt['grand_total'])
        row += 2
        ws.merge_range(row, 0, row, 6,
            '⚠ Document de gestion. Saisie obligatoire sur CIEL (pro.douane.gouv.fr) avant le 10 du mois suivant.',
            fmt['subtitle'])

    # ─────────────────────────────────────────────────────────────────
    def _write_lots_sheet(self, workbook, period):
        fmt = self._get_formats(workbook)
        ws = workbook.add_worksheet('Traçabilité lots')

        ws.set_column('A:A', 14)
        ws.set_column('B:B', 22)
        ws.set_column('C:D', 24)
        ws.set_column('E:E', 18)
        ws.set_column('F:F', 12)
        ws.set_column('G:G', 10)
        ws.set_column('H:H', 22)

        next_row = self._write_doc_header(ws, fmt, period, row_start=0)

        headers = ['N° Lot', 'Produit', 'Depuis', 'Vers', 'Date', 'Quantité', 'Unité', 'Référence']
        ws.set_row(next_row, 32)
        for col, h in enumerate(headers):
            ws.write(next_row, col, h, fmt['h_lot'])
        row = next_row + 1

        domain = [
            ('state', '=', 'done'),
            ('date', '>=', fields.Datetime.from_string(str(period.date_from))),
            ('date', '<=', fields.Datetime.from_string(str(period.date_to) + ' 23:59:59')),
            ('lot_id', '!=', False),
        ]
        smls = self.env['stock.move.line'].search(domain, order='lot_id, date asc')

        if not smls:
            ws.write(row, 0, 'Aucun mouvement avec numéro de lot.', fmt['subtitle'])
            return

        lots = {}
        for sml in smls:
            ln = sml.lot_id.name
            lots.setdefault(ln, []).append(sml)

        for lot_name, moves in sorted(lots.items()):
            ws.merge_range(row, 0, row, 7, f'Lot n° {lot_name}', fmt['lot_ref'])
            row += 1
            totals = {}
            for sml in moves:
                src = sml.location_id.complete_name or sml.location_id.name
                dst = sml.location_dest_id.complete_name or sml.location_dest_id.name
                uom = sml.product_uom_id.name if sml.product_uom_id else ''
                ref = sml.move_id.reference or sml.move_id.origin or ''
                ws.write(row, 0, '', fmt['c_lot'])
                ws.write(row, 1, sml.product_id.display_name, fmt['c_lot'])
                ws.write(row, 2, src, fmt['c_lot'])
                ws.write(row, 3, dst, fmt['c_lot'])
                ws.write(row, 4, sml.date.replace(tzinfo=None), fmt['d_lot'])
                ws.write(row, 5, sml.quantity, fmt['n_lot'])
                ws.write(row, 6, uom, fmt['c_lot'])
                ws.write(row, 7, ref, fmt['c_lot'])
                totals[(sml.product_id.name, uom)] = totals.get((sml.product_id.name, uom), 0.0) + sml.quantity
                row += 1
            summary = '  |  '.join(
                f'{int(q) if q == int(q) else round(q,3)} × {p} ({u})'
                for (p, u), q in sorted(totals.items())
            )
            ws.merge_range(row, 0, row, 7, f'  ↳ {summary}', fmt['lot_ref'])
            row += 2

        ws.freeze_panes(next_row + 1, 0)
