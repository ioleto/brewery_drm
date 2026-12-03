from odoo import api, fields, models


class BreweryDrmLine(models.Model):
    """
    Ligne DRM — agrégat mensuel par (catégorie d'accise × zone douanière).

    Formule DA pour la bière (France) :
    ─────────────────────────────────────
        DA (€) = HL sortis du suspensif × degré moyen × taux (€/hl/degré)

    NB : Contrairement aux spiritueux (taxés en €/HLap avec division par 100),
    la bière est taxée en €/hl/degré — pas de division par 100 !

    Pertes : la part des sorties qui part vers un emplacement « Pertes »
    (loss_hl) est exclue de la base taxable. Elle reste une sortie physique
    (le stock baisse) mais n'est pas une mise à la consommation.
    """
    _name = 'brewery.drm.line'
    _description = 'Ligne de DRM brasserie'
    _order = 'period_id, zone_type, excise_category_id'

    period_id = fields.Many2one(
        comodel_name='brewery.drm.period',
        string='Période DRM',
        required=True,
        ondelete='cascade',
    )
    excise_category_id = fields.Many2one(
        comodel_name='brewery.excise.category',
        string='Catégorie d\'accise',
        required=True,
    )
    zone_type = fields.Selection(
        selection=[
            ('suspensif', 'Dépôt suspensif (HD)'),
            ('acquitte', 'Droits acquittés (DA)'),
        ],
        string='Zone',
        required=True,
        default='suspensif',
    )
    lot_id = fields.Many2one(
        comodel_name='stock.lot',
        string='Numéro de lot',
        ondelete='set null',
        help='Lot Odoo associé à cette ligne. '
             'Le degré est repris depuis la fiche produit du lot.',
    )
    product_id = fields.Many2one(
        comodel_name='product.product',
        string='Produit',
        related='lot_id.product_id',
        store=True,
        readonly=True,
    )

    # ── Volumes en hectolitres ────────────────────────────────────────
    stock_opening_hl = fields.Float(
        string='Stock ouverture (HL)',
        digits=(12, 4),
        default=0.0,
    )
    entries_hl = fields.Float(
        string='Entrées (HL)',
        digits=(12, 4),
        default=0.0,
    )
    exits_hl = fields.Float(
        string='Sorties (HL)',
        digits=(12, 4),
        default=0.0,
    )
    loss_hl = fields.Float(
        string='Dont pertes (HL)',
        digits=(12, 4),
        default=0.0,
        help='Part des sorties envoyée vers un emplacement « Pertes » '
             '(casse, destruction). Exclue de la base taxable ; déclarée en '
             '« autres sorties » dans le DTI+.',
    )
    net_exits_hl = fields.Float(
        string='Sorties hors pertes (HL)',
        digits=(12, 4),
        compute='_compute_closing_and_da',
        store=True,
        help='Sorties moins pertes : volume réellement mis à la consommation '
             '(HD) ou vendu (DA).',
    )
    stock_closing_hl = fields.Float(
        string='Stock clôture (HL)',
        digits=(12, 4),
        compute='_compute_closing_and_da',
        store=True,
    )

    # ── Calculs fiscaux ───────────────────────────────────────────────
    avg_degree = fields.Float(
        string='Degré moyen (°)',
        digits=(5, 2),
        help='Titre alcoométrique moyen pondéré des sorties.',
    )
    da_base = fields.Float(
        string='Base DA (HL × degré)',
        digits=(12, 4),
        compute='_compute_closing_and_da',
        store=True,
        help='Base de calcul = HL sortis du suspensif × degré moyen.\n'
             'DA = Base × taux (€/hl/degré)',
    )
    da_amount = fields.Float(
        string='DA dû (€)',
        digits=(12, 2),
        compute='_compute_closing_and_da',
        store=True,
        help='Droits d\'accise = HL × degré × taux (€/hl/degré)\n'
             'Ex : 6,5 HL × 6° × 4,12 = 160,68 €',
    )
    move_count = fields.Integer(string='Nb mouvements', default=0)
    notes = fields.Text(string='Notes')

    @api.depends('stock_opening_hl', 'entries_hl', 'exits_hl', 'loss_hl',
                 'avg_degree', 'excise_category_id.rate_per_hl_degree', 'zone_type')
    def _compute_closing_and_da(self):
        for line in self:
            # Stock de clôture
            line.stock_closing_hl = (
                line.stock_opening_hl + line.entries_hl - line.exits_hl
            )
            # Sorties hors pertes (les pertes ne sont ni vendues ni taxées)
            line.net_exits_hl = max(line.exits_hl - line.loss_hl, 0.0)
            # DA calculé sur les SORTIES du suspensif (= mise à la consommation)
            # hors pertes. Formule bière FR : HL × degré × taux (€/hl/degré)
            # — sans division par 100
            if line.zone_type == 'suspensif' and line.net_exits_hl and line.avg_degree:
                line.da_base = line.net_exits_hl * line.avg_degree
                rate = (line.excise_category_id.rate_per_hl_degree
                        if line.excise_category_id else 0.0)
                line.da_amount = line.da_base * rate
            else:
                line.da_base = 0.0
                line.da_amount = 0.0
