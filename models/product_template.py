from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ProductTemplate(models.Model):
    """
    Extension du produit pour la comptabilité matière brasserie.
    On ajoute les informations fiscales/douanières sur chaque produit
    qui est soumis aux droits d'accise (bières principalement).
    """
    _inherit = 'product.template'

    is_excise_product = fields.Boolean(
        string='Soumis aux accises',
        default=False,
        help='Cocher pour les bières et boissons alcoolisées soumises aux droits d\'accise. '
             'Seuls ces produits seront pris en compte dans le calcul DRM.',
    )
    alcohol_degree = fields.Float(
        string='Titre alcoométrique (°)',
        digits=(5, 2),
        help='Titre alcoométrique volumique acquis (TAV) en degrés. '
             'Ex : 5.5 pour une bière à 5,5°. '
             'Utilisé pour la base DA bière : HL × degré (sans division par 100).',
    )
    volume_per_unit = fields.Float(
        string='Volume par unité (L)',
        digits=(8, 4),
        default=0.0,
        help='Pour les produits stockés en Unités (bouteilles, fûts) : volume en litres par unité.\n'
             'Ex : 0.33 pour une bouteille 33 cl, 0.75 pour une 75 cl, 30.0 pour un fût 30 L.\n'
             'Laisser à 0 pour les produits déjà en Litres (brassins en vrac).',
    )
    excise_category_id = fields.Many2one(
        comodel_name='brewery.excise.category',
        string='Catégorie d\'accise',
        help='Tranche douanière applicable à ce produit. '
             'Détermine le taux de DA appliqué lors de la mise à la consommation.',
    )

    @api.constrains('alcohol_degree', 'is_excise_product')
    def _check_alcohol_degree(self):
        for rec in self:
            if rec.is_excise_product and rec.alcohol_degree <= 0:
                raise ValidationError(
                    f'Le produit "{rec.name}" est marqué comme soumis aux accises '
                    f'mais son titre alcoométrique est nul ou négatif.'
                )

    @api.onchange('is_excise_product')
    def _onchange_is_excise_product(self):
        """Vider la catégorie si on décoche le produit accisable."""
        if not self.is_excise_product:
            self.excise_category_id = False
            self.alcohol_degree = 0.0
            self.volume_per_unit = 0.0

    @api.onchange('alcohol_degree', 'excise_category_id')
    def _onchange_check_degree_consistency(self):
        """
        Avertir si le degré saisi ne correspond pas à la tranche sélectionnée.
        Warning non-bloquant pour laisser de la flexibilité.
        """
        if not self.excise_category_id or not self.alcohol_degree:
            return
        cat = self.excise_category_id
        degree = self.alcohol_degree
        in_range = degree >= cat.degree_min
        if cat.degree_max:
            in_range = in_range and degree <= cat.degree_max
        if not in_range:
            return {
                'warning': {
                    'title': 'Incohérence degré / catégorie',
                    'message': (
                        f'Le degré {degree}° ne correspond pas à la tranche '
                        f'"{cat.name}" ({cat.degree_min}–{cat.degree_max}°). '
                        f'Vérifiez la catégorie d\'accise sélectionnée.'
                    ),
                }
            }
