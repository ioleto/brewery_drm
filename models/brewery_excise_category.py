from odoo import api, fields, models
from odoo.exceptions import ValidationError


class BreweryExciseCategory(models.Model):
    """
    Référentiel des catégories douanières pour la bière.

    Pour la BIÈRE en France, le taux est exprimé en €/hl/degré
    (et NON en €/HLap comme pour les spiritueux).

    Formule : DA = HL × degré × taux (€/hl/degré)

    Taux 2026 (source : douane.gouv.fr) :
        - Petites brasseries ≤ 200 000 hl        : 4,12 €/hl/degré
        - Bières > 2,8° (autres brasseries)       : 8,24 €/hl/degré
        - Bières ≤ 2,8° (autres brasseries)       : 4,12 €/hl/degré
    """
    _name = 'brewery.excise.category'
    _description = 'Catégorie d\'accise brasserie'
    _order = 'degree_min'

    name = fields.Char(
        string='Libellé',
        required=True,
        help='Ex : Petites brasseries ≤ 200 000 hl',
    )
    code_nc = fields.Char(
        string='Code NC',
        size=16,
        help='Numéro de nomenclature combinée douanière. Ex : 2203 00 01',
    )
    degree_min = fields.Float(
        string='Degré min (°)',
        digits=(5, 2),
        default=0.0,
    )
    degree_max = fields.Float(
        string='Degré max (°)',
        digits=(5, 2),
        help='Laisser à 0 pour une tranche sans limite supérieure.',
    )
    rate_per_hl_degree = fields.Float(
        string='Taux DA (€/hl/degré)',
        digits=(10, 4),
        help='Taux en euros par hectolitre et par degré d\'alcool.\n'
             'Formule : DA = HL × degré × taux\n'
             'Ex : 4,12 pour les petites brasseries ≤ 200 000 hl en 2026.\n'
             'À mettre à jour chaque année (arrêté publié au JO fin décembre).',
    )
    libelle_fiscal_dti = fields.Selection(
        selection=[
            # ── Bières ≤ 2,8° vol. ────────────────────────────────────────────
            ('BIERE_INF_2_8',                               'Bière ≤ 2,8° vol.'),
            ('BIERE_INF_2_8_PREMIX',                        'Bière ≤ 2,8° vol. — prémix'),

            # ── Bières taux normal (grandes brasseries) ───────────────────────
            ('BIERE_SUP_18_BRASSERIE_TAUX_NORMAL',          'Bière > 18° vol. — brasserie taux normal'),
            ('BIERE_SUP_2_8_BRASSERIE_TAUX_NORMAL',         'Bière > 2,8° vol. — brasserie taux normal'),
            ('BIERE_SUP_2_8_BRASSERIE_TAUX_NORMAL_PREMIX',  'Bière > 2,8° vol. — brasserie taux normal — prémix'),

            # ── Petites brasseries ≤ 10 000 hl ───────────────────────────────
            ('BIERE_SUP_18_PETITE_BRASSERIE_10000',         'Bière > 18° vol. — petite brasserie ≤ 10 000 hl'),
            ('BIERE_SUP_2_8_PETITE_BRASSERIE_10000',        'Bière > 2,8° vol. — petite brasserie ≤ 10 000 hl'),
            ('BIERE_SUP_2_8_PETITE_BRASSERIE_10000_PREMIX', 'Bière > 2,8° vol. — petite brasserie ≤ 10 000 hl — prémix'),

            # ── Petites brasseries 10 001–50 000 hl ──────────────────────────
            ('BIERE_SUP_18_PETITE_BRASSERIE_50000',         'Bière > 18° vol. — petite brasserie ≤ 50 000 hl'),
            ('BIERE_SUP_2_8_PETITE_BRASSERIE_50000',        'Bière > 2,8° vol. — petite brasserie ≤ 50 000 hl'),
            ('BIERE_SUP_2_8_PETITE_BRASSERIE_50000_PREMIX', 'Bière > 2,8° vol. — petite brasserie ≤ 50 000 hl — prémix'),

            # ── Petites brasseries 50 001–200 000 hl ─────────────────────────
            ('BIERE_SUP_18_PETITE_BRASSERIE_200000',         'Bière > 18° vol. — petite brasserie ≤ 200 000 hl'),
            ('BIERE_SUP_2_8_PETITE_BRASSERIE_200000',        'Bière > 2,8° vol. — petite brasserie ≤ 200 000 hl ✓ (cas courant)'),
            ('BIERE_SUP_2_8_PETITE_BRASSERIE_200000_PREMIX', 'Bière > 2,8° vol. — petite brasserie ≤ 200 000 hl — prémix'),
        ],
        string='Libellé fiscal DTI+',
        help='Libellé fiscal EXACT du XSD CIEL v1.0.25 (douane.gouv.fr).\n'
             'Pour une petite brasserie artisanale ≤ 200 000 hl/an brassant des bières > 2,8° :\n'
             '→ BIERE_SUP_2_8_PETITE_BRASSERIE_200000\n'
             'ATTENTION : toute valeur incorrecte entraîne le rejet intégral du fichier par CIEL.',
    )
    active = fields.Boolean(default=True)
    product_ids = fields.One2many(
        comodel_name='product.template',
        inverse_name='excise_category_id',
        string='Produits associés',
    )
    product_count = fields.Integer(
        string='Nb produits',
        compute='_compute_product_count',
    )

    @api.depends('product_ids')
    def _compute_product_count(self):
        for rec in self:
            rec.product_count = len(rec.product_ids)

    @api.constrains('degree_min', 'degree_max')
    def _check_degree_range(self):
        for rec in self:
            if rec.degree_max and rec.degree_max <= rec.degree_min:
                raise ValidationError(
                    f'Le degré maximum ({rec.degree_max}°) doit être '
                    f'supérieur au degré minimum ({rec.degree_min}°).'
                )

    # Odoo ≥ 17 : name_get() n'est plus appelé, on surcharge display_name.
    @api.depends('name', 'degree_min', 'degree_max')
    def _compute_display_name(self):
        for rec in self:
            if rec.degree_max:
                rec.display_name = f'{rec.name} ({rec.degree_min}–{rec.degree_max}°)'
            else:
                rec.display_name = f'{rec.name} (> {rec.degree_min}°)'
