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
    brewery_drm_accounting_method = fields.Selection(
        selection=[
            ('all_moves', 'Tous les mouvements de stock'),
            ('bottling_only', 'Uniquement embouteillage (conforme douanes françaises)'),
        ],
        string='Méthode comptable DRM',
        default='all_moves',
        help=(
            'Détermine comment les mouvements de stock sont comptabilisés en DRM :\n\n'
            '• Tous les mouvements (par défaut) : comptabilise tous les transferts entre zones\n'
            '  (brassins, repos, transferts, embouteillage) au moment où ils surviennent.\n'
            '  → Dossier DRM plus détaillé, plusieurs mois peuvent avoir des lignes.\n\n'
            '• Uniquement embouteillage (douanes FR) : comptabilise UNIQUEMENT les transferts\n'
            '  du suspensif vers acquitté (embouteillage). Les brassins non embouteillés restent\n'
            '  en stock suspensif et seront comptabilisés le mois de leur embouteillage.\n'
            '  → Les mois sans embouteillage auront un export DRM VIDE (comportement attendu).\n'
            '  → Conforme à la réglementation douanière : la bière n\'existe fiscalement\n'
            '     qu\'une fois embouteillée et transférée en zone acquitté.'
        ),
    )
