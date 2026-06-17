{
    'name': 'Brewery DRM — Comptabilité matière brasserie',
    'version': '19.0.1.0.0',
    'summary': 'Génération de la Déclaration Récapitulative Mensuelle (DRM) pour les douanes françaises',
    'description': """
        Module de comptabilité matière pour brasseries artisanales.
        - Catégories d'accise configurables (tranches de degré alcoométrique)
        - Suivi des emplacements par zone douanière (suspensif / acquitté)
        - Calcul automatique des DRM mensuelles depuis les mouvements de stock
        - Export Excel au format DRM douanes françaises
    """,
    'author': 'Votre Brasserie',
    'license': 'LGPL-3',
    'category': 'Manufacturing',
    'depends': ['stock', 'mrp', 'mail'],
    'data': [
        'security/ir.model.access.csv',
        'views/brewery_excise_category_views.xml',
        'views/product_template_views.xml',
        'views/stock_location_views.xml',
        'views/brewery_drm_period_views.xml',
        'views/menu.xml',
    ],
    'installable': True,
    'application': False,
}
