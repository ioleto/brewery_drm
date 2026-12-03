from odoo import fields, models


class StockLocation(models.Model):
    """
    Extension des emplacements de stock pour la comptabilité matière douanière.

    Chaque emplacement reçoit une zone douanière qui détermine comment
    les mouvements vers/depuis cet emplacement sont comptabilisés en DRM.

    Paramétrage recommandé pour une brasserie :
        - Fermenteurs, tanks de garde    → suspensif
        - Stock bouteilles prêtes vente  → acquitté
        - Réception matières premières   → none (ou suspensif selon config)
        - Zone expédition / clients      → none (externe)
        - Casse, fûts/bouteilles détruits → perte (retire les droits)
    """
    _inherit = 'stock.location'

    excise_zone = fields.Selection(
        selection=[
            ('none', 'Hors zone accise'),
            ('suspensif', 'Dépôt suspensif (HD)'),
            ('acquitte', 'Droits acquittés (DA)'),
            ('perte', 'Pertes (casse, destruction)'),
        ],
        string='Zone douanière',
        default='none',
        help=(
            'Définit le statut douanier de cet emplacement :\n'
            '• Hors zone accise : flux non suivi (matières premières, emballages…)\n'
            '• Dépôt suspensif : bière en cours de production/garde (fermenteurs, tanks) — Hors Droits\n'
            '• Droits acquittés : stock bouteilles prêtes à la vente — DA payés à ce stade\n'
            '• Pertes : casse, fût ou bouteille détruit. Un mouvement vers cet emplacement '
            'retire le volume de la base taxable de la DRM (déclaré en « autres sorties »). '
            "L'emplacement virtuel de rebut d'Odoo peut aussi être configuré ainsi."
        ),
    )
