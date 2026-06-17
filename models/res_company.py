from odoo import fields, models


class ResCompany(models.Model):
    """
    Extension de la société pour les contributions indirectes (CIEL/DTI+).
    """
    _inherit = 'res.company'

    numero_agrement_accise = fields.Char(
        string='Numéro d\'agrément accise',
        size=13,
        help='Numéro d\'agrément d\'entrepositaire agréé (numéro d\'accises).\n'
             'Format : 2 lettres + 11 alphanumériques, ex : FR00012345678.\n'
             'Obligatoire pour l\'export DTI+ vers CIEL.',
    )
