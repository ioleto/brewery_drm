from odoo import api, fields, models
from odoo.exceptions import UserError


class BreweryDrmPeriod(models.Model):
    """
    Période mensuelle de Déclaration Récapitulative Mensuelle (DRM).

    Cycle de vie :
        draft → computed → validated → exported

    Une seule DRM par mois et par société.
    Le calcul agrège tous les stock.move validés dans l'intervalle
    de dates sur les produits marqués is_excise_product=True.
    """
    _name = 'brewery.drm.period'
    _description = 'Période DRM brasserie'
    _order = 'date_from desc'
    _rec_name = 'display_name'
    _inherit = ['mail.thread', 'mail.activity.mixin']

    # ── Identification ─────────────────────────────────────────────────
    name = fields.Char(
        string='Référence',
        readonly=True,
        copy=False,
        default='/',
        help='Généré automatiquement : DRM/AAAA/MM',
    )
    date_from = fields.Date(
        string='Début de période',
        required=True,
    )
    date_to = fields.Date(
        string='Fin de période',
        required=True,
    )
    warehouse_id = fields.Many2one(
        comodel_name='stock.warehouse',
        string='Entrepôt',
        help='Entrepôt douanier concerné par cette DRM. '
             "Son adresse et son nom apparaîtront dans l'export Excel.",
    )
    company_id = fields.Many2one(
        comodel_name='res.company',
        string='Société',
        required=True,
        default=lambda self: self.env.company,
    )
    state = fields.Selection(
        selection=[
            ('draft', 'Brouillon'),
            ('computed', 'Calculé'),
            ('validated', 'Validé'),
            ('exported', 'Exporté'),
        ],
        string='État',
        default='draft',
        readonly=True,
        copy=False,
        tracking=True,
    )

    # ── Lignes calculées ───────────────────────────────────────────────
    line_ids = fields.One2many(
        comodel_name='brewery.drm.line',
        inverse_name='period_id',
        string='Lignes DRM',
        readonly=True,
    )

    # ── Totaux ─────────────────────────────────────────────────────────
    total_entries_hl = fields.Float(
        string='Total entrées (HL)',
        compute='_compute_totals',
        store=True,
        digits=(12, 4),
    )
    total_exits_hl = fields.Float(
        string='Total sorties (HL)',
        compute='_compute_totals',
        store=True,
        digits=(12, 4),
    )
    total_loss_hl = fields.Float(
        string='Total pertes (HL)',
        compute='_compute_totals',
        store=True,
        digits=(12, 4),
        help='Volumes envoyés vers un emplacement « Pertes » : '
             'exclus de la base taxable.',
    )
    total_da_base = fields.Float(
        string='Base DA totale (HL×°)',
        compute='_compute_totals',
        store=True,
        digits=(12, 4),
    )
    total_da_amount = fields.Float(
        string='Total DA dû (€)',
        compute='_compute_totals',
        store=True,
        digits=(12, 2),
    )

    loss_report = fields.Text(
        string='Compte rendu des pertes',
        readonly=True,
        copy=False,
        help='Rempli par le calcul : pertes déduites de la base taxable et '
             'points à vérifier (pertes sur du stock dont les droits ont '
             'déjà été acquittés lors d\'une période précédente).',
    )
    notes = fields.Text(string='Observations / Commentaires douanes')
    exported_on = fields.Datetime(string='Date d\'export', readonly=True, copy=False)

    # ── Computed display name ──────────────────────────────────────────
    display_name = fields.Char(compute='_compute_display_name', store=True)

    @api.depends('name', 'date_from', 'date_to')
    def _compute_display_name(self):
        for rec in self:
            if rec.date_from:
                rec.display_name = f'DRM {rec.date_from.strftime("%B %Y").capitalize()}'
            else:
                rec.display_name = rec.name or '/'

    @api.depends('line_ids.entries_hl', 'line_ids.exits_hl', 'line_ids.loss_hl',
                 'line_ids.da_base', 'line_ids.da_amount')
    def _compute_totals(self):
        for rec in self:
            rec.total_entries_hl = sum(rec.line_ids.mapped('entries_hl'))
            rec.total_exits_hl = sum(rec.line_ids.mapped('exits_hl'))
            rec.total_loss_hl = sum(rec.line_ids.mapped('loss_hl'))
            rec.total_da_base = sum(rec.line_ids.mapped('da_base'))
            rec.total_da_amount = sum(rec.line_ids.mapped('da_amount'))

    # ── Séquence ───────────────────────────────────────────────────────
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                if vals.get('date_from'):
                    from datetime import date
                    d = fields.Date.to_date(vals['date_from'])
                    vals['name'] = f'DRM/{d.year}/{d.month:02d}'
        return super().create(vals_list)

    # ── Contraintes ────────────────────────────────────────────────────
    # Odoo 19 : _sql_constraints n'est plus lu (simple avertissement au
    # chargement) ; il faut déclarer un models.Constraint.
    _unique_period_company = models.Constraint(
        'UNIQUE(date_from, date_to, company_id)',
        'Une DRM existe déjà pour cette période et cette société.',
    )

    def _check_state(self, allowed_states):
        for rec in self:
            if rec.state not in allowed_states:
                raise UserError(
                    f'Cette opération n\'est pas possible en état « {rec.state} ».'
                )

    # ── Transitions d'état ─────────────────────────────────────────────
    def action_compute(self):
        """Lance le wizard de calcul des lignes DRM."""
        self._check_state(['draft', 'computed'])
        return {
            'type': 'ir.actions.act_window',
            'name': 'Calculer la DRM',
            'res_model': 'brewery.drm.compute.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_period_id': self.id},
        }

    def action_validate(self):
        self._check_state(['computed'])
        self.write({'state': 'validated'})

    def action_reset_draft(self):
        self._check_state(['computed', 'validated'])
        self.write({'state': 'draft'})

    def action_export_dti(self):
        """Génère le fichier XML DTI+ pour import dans CIEL (douanes françaises)."""
        self._check_state(['validated', 'exported'])
        self.write({
            'state': 'exported',
            'exported_on': fields.Datetime.now(),
        })
        return self.env['brewery.drm.dti'].action_export(self)

    def action_export_excel(self):
        """Génère et télécharge le fichier Excel DRM."""
        self._check_state(['validated', 'exported'])
        self.write({
            'state': 'exported',
            'exported_on': fields.Datetime.now(),
        })
        return self.env['brewery.drm.excel'].action_export(self)
