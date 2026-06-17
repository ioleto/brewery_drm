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
    Générateur d'export Excel DRM au format attendu par les douanes françaises.

    Structure du fichier :
        Onglet 1 : "DRM_AAAA_MM"   → Tableau comptabilité matière
        Onglet 2 : "Récapitulatif" → Totaux et montants DA par catégorie

    Colonnes du tableau DRM (correspondance douanes) :
        A : Catégorie d'accise
        B : Code NC
        C : Zone (HD/DA)
        D : Stock ouverture (HL)
        E : Entrées (HL)
        F : Sorties (HL)
        G : Stock clôture (HL)
        H : Degré moyen (°)
        I : VAP (HLap)
        J : Taux DA (€/HLap)
        K : Montant DA dû (€)
    """
    _name = 'brewery.drm.excel'
    _description = 'Export Excel DRM'

    def action_export(self, period):
        if xlsxwriter is None:
            raise UserError(
                'La bibliothèque xlsxwriter n\'est pas installée.\n'
                'Exécutez : pip install xlsxwriter'
            )

        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})

        self._write_drm_sheet(workbook, period)
        self._write_recap_sheet(workbook, period)

        workbook.close()
        output.seek(0)
        xlsx_data = output.read()

        # Attacher le fichier à la période et retourner l'action de téléchargement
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

    def _get_formats(self, workbook):
        """Définit les formats de cellules réutilisables."""
        return {
            'title': workbook.add_format({
                'bold': True, 'font_size': 14,
                'font_color': '#1D4E89', 'bottom': 2,
                'bottom_color': '#1D4E89',
            }),
            'subtitle': workbook.add_format({
                'italic': True, 'font_size': 10,
                'font_color': '#666666',
            }),
            'header': workbook.add_format({
                'bold': True, 'font_size': 10,
                'bg_color': '#1D4E89', 'font_color': '#FFFFFF',
                'border': 1, 'border_color': '#FFFFFF',
                'text_wrap': True, 'align': 'center', 'valign': 'vcenter',
            }),
            'header_zone': workbook.add_format({
                'bold': True, 'font_size': 10,
                'bg_color': '#2E75B6', 'font_color': '#FFFFFF',
                'border': 1, 'border_color': '#FFFFFF',
                'text_wrap': True, 'align': 'center', 'valign': 'vcenter',
            }),
            'text': workbook.add_format({
                'font_size': 10, 'border': 1,
                'border_color': '#D9D9D9', 'valign': 'vcenter',
            }),
            'text_bold': workbook.add_format({
                'font_size': 10, 'bold': True, 'border': 1,
                'border_color': '#D9D9D9', 'valign': 'vcenter',
            }),
            'number': workbook.add_format({
                'font_size': 10, 'num_format': '#,##0.0000',
                'border': 1, 'border_color': '#D9D9D9',
                'align': 'right', 'valign': 'vcenter',
            }),
            'number_eur': workbook.add_format({
                'font_size': 10, 'num_format': '#,##0.00 €',
                'border': 1, 'border_color': '#D9D9D9',
                'align': 'right', 'valign': 'vcenter',
            }),
            'number_bold': workbook.add_format({
                'font_size': 10, 'bold': True, 'num_format': '#,##0.0000',
                'border': 1, 'border_color': '#D9D9D9',
                'align': 'right', 'valign': 'vcenter',
                'bg_color': '#EBF3FB',
            }),
            'total_eur': workbook.add_format({
                'font_size': 11, 'bold': True, 'num_format': '#,##0.00 €',
                'border': 2, 'border_color': '#1D4E89',
                'align': 'right', 'valign': 'vcenter',
                'bg_color': '#1D4E89', 'font_color': '#FFFFFF',
            }),
            'zone_susp': workbook.add_format({
                'font_size': 10, 'bold': True,
                'bg_color': '#FFF2CC', 'font_color': '#7F6000',
                'border': 1, 'border_color': '#D9D9D9',
                'align': 'center', 'valign': 'vcenter',
            }),
            'zone_acq': workbook.add_format({
                'font_size': 10, 'bold': True,
                'bg_color': '#E2EFDA', 'font_color': '#375623',
                'border': 1, 'border_color': '#D9D9D9',
                'align': 'center', 'valign': 'vcenter',
            }),
            'row_susp': workbook.add_format({
                'font_size': 10, 'bg_color': '#FFFCE8',
                'border': 1, 'border_color': '#D9D9D9', 'valign': 'vcenter',
            }),
            'row_acq': workbook.add_format({
                'font_size': 10, 'bg_color': '#F4FAF0',
                'border': 1, 'border_color': '#D9D9D9', 'valign': 'vcenter',
            }),
            'num_susp': workbook.add_format({
                'font_size': 10, 'num_format': '#,##0.0000',
                'bg_color': '#FFFCE8', 'border': 1,
                'border_color': '#D9D9D9', 'align': 'right', 'valign': 'vcenter',
            }),
            'num_acq': workbook.add_format({
                'font_size': 10, 'num_format': '#,##0.0000',
                'bg_color': '#F4FAF0', 'border': 1,
                'border_color': '#D9D9D9', 'align': 'right', 'valign': 'vcenter',
            }),
            'eur_acq': workbook.add_format({
                'font_size': 10, 'num_format': '#,##0.00 €',
                'bg_color': '#F4FAF0', 'border': 1,
                'border_color': '#D9D9D9', 'align': 'right', 'valign': 'vcenter',
            }),
        }

    def _write_drm_sheet(self, workbook, period):
        """Onglet principal de comptabilité matière."""
        fmt = self._get_formats(workbook)
        month_label = period.date_from.strftime('%B %Y').capitalize()
        ws = workbook.add_worksheet(f'DRM_{period.date_from.strftime("%Y_%m")}')

        # Largeurs de colonnes
        ws.set_column('A:A', 30)  # Catégorie
        ws.set_column('B:B', 14)  # Code NC
        ws.set_column('C:C', 10)  # Zone
        ws.set_column('D:G', 14)  # Volumes
        ws.set_column('H:H', 10)  # Degré
        ws.set_column('I:I', 12)  # VAP
        ws.set_column('J:J', 14)  # Taux DA
        ws.set_column('K:K', 16)  # Montant DA

        # ── En-tête document ──────────────────────────────────────────
        ws.merge_range('A1:K1', '', fmt['title'])
        ws.write('A1', f'DÉCLARATION RÉCAPITULATIVE MENSUELLE (DRM) — {month_label}', fmt['title'])
        ws.write('A2', f'Société : {period.company_id.name}', fmt['subtitle'])
        ws.write('A3', f'Période : {period.date_from} au {period.date_to}', fmt['subtitle'])
        ws.write('A4', f'Référence : {period.name}', fmt['subtitle'])
        ws.write_blank('B2', None, fmt['subtitle'])
        ws.write_blank('B3', None, fmt['subtitle'])

        # ── En-têtes colonnes ─────────────────────────────────────────
        headers = [
            'Catégorie d\'accise', 'Code NC', 'Zone',
            'Stock\nouverture\n(HL)', 'Entrées\n(HL)', 'Sorties\n(HL)',
            'Stock\nclôture\n(HL)', 'Degré\nmoyen (°)', 'Base DA\n(HL×°)',
            'Taux DA\n(€/HLap)', 'Montant DA\ndû (€)',
        ]
        ws.set_row(5, 40)
        for col, h in enumerate(headers):
            ws.write(5, col, h, fmt['header'])

        # ── Lignes DRM ────────────────────────────────────────────────
        row = 6
        zone_labels = {'suspensif': 'HD', 'acquitte': 'DA'}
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
            ws.write(row, 7, line.avg_degree if is_susp else '', fmt_num if not is_susp else fmt_row)
            ws.write(row, 8, line.da_base or '', fmt_num)
            ws.write(row, 9, line.excise_category_id.rate_per_hl_degree or '', fmt_num)
            ws.write(row, 10, line.da_amount or '', fmt['eur_acq'] if not is_susp else fmt_row)
            row += 1

        # ── Ligne totaux ──────────────────────────────────────────────
        ws.set_row(row, 20)
        ws.write(row, 0, 'TOTAUX', fmt['text_bold'])
        ws.write_blank(row, 1, None, fmt['text_bold'])
        ws.write_blank(row, 2, None, fmt['text_bold'])
        ws.write(row, 3, period.total_entries_hl, fmt['number_bold'])
        ws.write(row, 4, period.total_entries_hl, fmt['number_bold'])
        ws.write(row, 5, period.total_exits_hl, fmt['number_bold'])
        ws.write_blank(row, 6, None, fmt['number_bold'])
        ws.write_blank(row, 7, None, fmt['number_bold'])
        ws.write(row, 8, period.total_da_base, fmt['number_bold'])
        ws.write_blank(row, 9, None, fmt['number_bold'])
        ws.write(row, 10, period.total_da_amount, fmt['total_eur'])

        # ── Pied de page ──────────────────────────────────────────────
        row += 2
        ws.write(row, 0, f'Exporté le : {fields.Datetime.now().strftime("%d/%m/%Y %H:%M")}', fmt['subtitle'])
        ws.write(row, 0, f'Nb de mouvements pris en compte : {sum(period.line_ids.mapped("move_count"))}', fmt['subtitle'])

        # Figer la ligne d'en-tête
        ws.freeze_panes(6, 0)

    def _write_recap_sheet(self, workbook, period):
        """Onglet récapitulatif par catégorie d'accise."""
        fmt = self._get_formats(workbook)
        ws = workbook.add_worksheet('Récapitulatif DA')

        ws.set_column('A:A', 30)
        ws.set_column('B:B', 14)
        ws.set_column('C:F', 14)

        month_label = period.date_from.strftime('%B %Y').capitalize()
        ws.write('A1', f'Récapitulatif droits d\'accise — {month_label}', fmt['title'])
        ws.write('A2', f'Référence : {period.name}', fmt['subtitle'])

        headers = ['Catégorie', 'Code NC', 'VAP total (HLap)', 'Taux (€/HLap)', 'DA dû (€)']
        ws.set_row(3, 30)
        for col, h in enumerate(headers):
            ws.write(3, col, h, fmt['header'])

        # Agréger par catégorie (seulement les lignes acquittées génèrent du DA)
        by_cat = {}
        for line in period.line_ids.filtered(lambda l: l.zone_type == 'acquitte'):
            cat = line.excise_category_id
            if cat.id not in by_cat:
                by_cat[cat.id] = {
                    'name': cat.name,
                    'code_nc': cat.code_nc or '',
                    'rate': cat.rate_per_hl_degree,
                    'vap': 0.0,
                    'da': 0.0,
                }
            by_cat[cat.id]['vap'] += line.da_base
            by_cat[cat.id]['da'] += line.da_amount

        row = 4
        for data in by_cat.values():
            ws.write(row, 0, data['name'], fmt['text'])
            ws.write(row, 1, data['code_nc'], fmt['text'])
            ws.write(row, 2, data['vap'], fmt['number'])
            ws.write(row, 3, data['rate'], fmt['number'])
            ws.write(row, 4, data['da'], fmt['number_eur'])
            row += 1

        # Total
        ws.write(row, 0, 'TOTAL DA DÛ CE MOIS', fmt['text_bold'])
        ws.write_blank(row, 1, None, fmt['text_bold'])
        ws.write_blank(row, 2, None, fmt['text_bold'])
        ws.write_blank(row, 3, None, fmt['text_bold'])
        ws.write(row, 4, period.total_da_amount, fmt['total_eur'])

        row += 2
        ws.write(row, 0, '⚠ Ce document est un export de gestion. '
                         'La DRM officielle doit être saisie sur le portail PRODOUANE.',
                 fmt['subtitle'])
