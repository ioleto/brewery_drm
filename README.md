# brewery_drm
brewery drm module for odoo

## Emplacement « Pertes »

Dans *Inventaire → Configuration → Emplacements*, une zone douanière **Pertes (casse, destruction)** est disponible.
Un mouvement de stock vers cet emplacement (fût ou bouteille cassé, bière détruite) retire le volume de la base taxable de la DRM :

- **depuis le suspensif** : sortie du HD déclarée sans paiement des droits ;
- **depuis les droits acquittés**, si le même lot est sorti du suspensif *et* entré en acquitté sur la période : le volume est retiré de la base taxable et de l'entrée en DA (les droits disparaissent de la DRM) ;
- **depuis du stock déjà acquitté sur une période précédente** : déclaré en « autres sorties » DA, mais les droits déjà payés ne sont pas annulés (avertissement dans le compte rendu — à voir avec le service des douanes).

Dans le DTI+, les pertes sont déclarées en `autres-sorties` (HD et DA) avec une observation générée automatiquement (RG18).
L'emplacement virtuel de rebut d'Odoo peut aussi être configuré en zone « Pertes ».
