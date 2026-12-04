from odoo import fields, models


class StockMoveLine(models.Model):
    """
    Rattachement manuel d'un mouvement à une période DRM.

    Cas d'usage : une perte (casse, fût détruit) réellement constatée en
    novembre mais saisie dans Odoo le 4 décembre. Par défaut le mouvement
    relève de la DRM de décembre (date réelle). L'utilisateur peut, s'il le
    justifie, renseigner une date de rattachement en novembre. Ce choix
    n'est jamais fait automatiquement (enjeu fiscal).
    """
    _inherit = 'stock.move.line'

    brewery_drm_date = fields.Date(
        string='Date de rattachement DRM',
        copy=False,
        help="Date utilisée pour rattacher ce mouvement à une DRM mensuelle. "
             "Vide : la date réelle du mouvement est utilisée.\n"
             "À ne renseigner que pour une perte réellement constatée pendant "
             "une période antérieure et saisie après sa clôture.",
    )
