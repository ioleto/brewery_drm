{
    'name': 'Brewery DRM',
    'version': '19.0.1.2.0',
    'summary': 'Comptabilité matière & DRM brasserie — Douanes françaises',
    'description': """
Gestion de la Déclaration Récapitulative Mensuelle (DRM) pour les brasseries artisanales françaises.

Fonctionnalités :
- Catégories d'accise configurables (tranches de degré alcoométrique)
- Suivi des emplacements par zone douanière (suspensif HD / droits acquittés DA)
- Calcul automatique des DRM mensuelles depuis les mouvements de stock Odoo
- Traçabilité des lots par fermenteur et par format de bouteille
- Export Excel au format comptabilité matière (conforme CIEL / douanes françaises)
- Emplacement « Pertes » : casse, fût ou bouteille détruit → volume retiré de la base taxable

Formule bière France : DA (€) = HL × degré × taux (€/hl/degré)
    """,
    'author': 'ioleTo',
    'website': 'https://ioleto.fr',
    'license': 'LGPL-3',
    'category': 'Manufacturing',
    'sequence': 1,
    'depends': ['stock', 'mrp', 'mail'],
    'data': [
        'security/ir.model.access.csv',
        'views/brewery_excise_category_views.xml',
        'views/product_template_views.xml',
        'views/stock_location_views.xml',
        'views/brewery_drm_period_views.xml',
        'views/res_company_views.xml',
        'views/stock_move_line_views.xml',
        'views/menu.xml',
    ],
    'images': ['static/description/icon.png'],
    'installable': True,
    'application': True,
    'lang': 'fr_FR',
}
