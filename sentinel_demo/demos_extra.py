"""Démos ajoutées hors du paquet de modèles (pas besoin de relancer le notebook 07).

Chaque démo a la même forme que celles de manifest.json (`Pack.demos`) ; ses vidéos sont téléchargées à la demande
depuis le serveur de fichiers, au même chemin relatif (serveur_fichiers/donnees/demos/…), puis rangées dans le dossier
du paquet. Une démo peut fournir, par vidéo (clé = « chemin ») :
  - « zones » : zones et lignes prêtes à l'emploi (format de zones.json, coordonnées normalisées 0-1) ;
  - « alertes » : réglages d'alertes propres à cette caméra (format de alertes.json, entrée « cameras »).
Ils sont posés au premier lancement de la démo seulement : ce que l'utilisateur modifie ensuite est conservé.
"""
from __future__ import annotations

_PARKING = "demos/parking_nuit/parking_nuit.mp4"

DEMOS_SUPPLEMENTAIRES = [
    {
        "id": "parking_nuit",
        "titre": "Parking de nuit, sous la neige (zones prêtes)",
        "categorie": "seule",
        "dataset": "enregistrement réel, 4 i/s",
        "description": "Caméra fixe en hauteur sur un parking : dépose minute surveillée (stationnement), zone de "
                       "comptage du parking, deux lignes de comptage et des alertes personnalisées déjà réglées.",
        "classes": ["personne", "vehicule"],
        "videos": [{"chemin": _PARKING, "camera": "parking"}],
        "zones": {
            _PARKING: {
                "m_per_px": 0.0,
                "lines": [
                    {"name": "Voie principale", "p1": [0.602, 0.468], "p2": [0.789, 0.426], "color": [255, 0, 255],
                     "active": True, "classes": [0, 1], "sens": "deux", "evenement": False},
                    {"name": "Allée du bâtiment", "p1": [0.055, 0.718], "p2": [0.266, 0.662], "color": [0, 200, 255],
                     "active": True, "classes": [0, 1], "sens": "deux", "evenement": False},
                ],
                "zones": [
                    {"name": "Dépose minute", "kind": "stationnement", "seuil": 30.0, "classes": [1], "active": True,
                     "points": [[0.258, 0.051], [0.324, 0.051], [0.305, 0.232], [0.270, 0.537], [0.250, 1.0],
                                [0.047, 1.0], [0.117, 0.648], [0.180, 0.370], [0.234, 0.148]]},
                    {"name": "Parking", "kind": "comptage", "seuil": 0.0, "classes": [0, 1], "active": True,
                     "points": [[0.324, 0.072], [0.469, 0.072], [0.547, 0.273], [0.602, 0.398], [0.672, 0.593],
                                [0.672, 0.787], [0.656, 1.0], [0.258, 1.0], [0.254, 0.787], [0.270, 0.537],
                                [0.305, 0.232]]},
                ],
            },
        },
        "alertes": {
            _PARKING: {
                "nom": "Parking de nuit",
                # les voitures garées restent immobiles toute la vidéo : l'alerte « véhicule immobile » partout à
                # l'image est repoussée à 1 h ; la dépose minute garde son propre seuil (30 s)
                "defauts": {"stationnement": {"active": True, "popup": True, "son": True, "gravite": 0,
                                              "seuil": 3600.0}},
                "regles": [
                    {"id": "parking01", "nom": "Piéton qui s'attarde sur le parking", "declencheur": "duree",
                     "classes": [0], "zone": "Parking", "seuil": 60.0, "gravite": 2, "popup": True, "son": True},
                    {"id": "parking02", "nom": "Passage sur la voie principale", "declencheur": "ligne",
                     "classes": [1], "ligne": "Voie principale", "sens": "deux", "gravite": 1, "popup": False,
                     "son": False},
                    {"id": "parking03", "nom": "Plus de 3 piétons sur l'allée du bâtiment", "declencheur": "nombre",
                     "classes": [0], "zone": "Dépose minute", "seuil": 3.0, "delai_s": 60.0, "gravite": 2,
                     "popup": True, "son": False},
                ],
            },
        },
    },
]


# ------------------------------------------------------------------------------------ métrobus (embouteillage)
# Vidéo 4K 30 i/s publiée telle quelle. Vue d'une passerelle : à gauche des voies bouchées, au centre le quai et la
# voie réservée du métrobus, à droite des voies fluides.
_METROBUS = "demos/metrobus/metrobus.mp4"

DEMOS_SUPPLEMENTAIRES += [
    {
        "id": "metrobus",
        "titre": "Station de métrobus : embouteillage et quai bondé (zones prêtes)",
        "categorie": "seule",
        "dataset": "vidéo libre de droits, 4K",
        "description": "Vue d'une passerelle : voies de gauche bouchées, voies de droite fluides, quai de bus bondé et "
                       "voie réservée interdite aux piétons. Alertes d'embouteillage, d'affluence et d'intrusion.",
        "classes": ["personne", "vehicule"],
        "videos": [{"chemin": _METROBUS, "camera": "métrobus"}],
        "zones": {_METROBUS: {'m_per_px': 0.0, 'lines': [{'name': 'Descente du quai', 'p1': [0.336, 0.569], 'p2': [0.457, 0.597], 'color': [0, 200, 255], 'active': True, 'classes': [0], 'sens': 'deux', 'evenement': False}, {'name': 'Arrivée du métrobus', 'p1': [0.508, 0.528], 'p2': [0.66, 0.528], 'color': [255, 0, 255], 'active': True, 'classes': [1], 'sens': 'deux', 'evenement': False}, {'name': 'Voies de droite', 'p1': [0.719, 0.653], 'p2': [1.0, 0.597], 'color': [255, 0, 255], 'active': True, 'classes': [1], 'sens': 'deux', 'evenement': False}, {'name': 'Voies de gauche', 'p1': [0.176, 0.271], 'p2': [0.195, 0.514], 'color': [255, 0, 255], 'active': True, 'classes': [1], 'sens': 'deux', 'evenement': False}], 'zones': [{'name': 'Voies de gauche', 'kind': 'comptage', 'seuil': 0.0, 'classes': [1], 'active': True, 'points': [[0.0, 0.389], [0.234, 0.243], [0.438, 0.118], [0.488, 0.104], [0.469, 0.153], [0.328, 0.333], [0.133, 0.569], [0.0, 0.625]]}, {'name': 'Voies de droite', 'kind': 'comptage', 'seuil': 0.0, 'classes': [1], 'active': True, 'points': [[0.621, 0.139], [0.688, 0.139], [0.875, 0.278], [1.0, 0.458], [1.0, 1.0], [0.773, 1.0], [0.688, 0.556], [0.633, 0.278]]}, {'name': 'Quai du métrobus', 'kind': 'comptage', 'seuil': 0.0, 'classes': [0], 'active': True, 'points': [[0.431, 0.257], [0.543, 0.257], [0.512, 0.368], [0.441, 0.597], [0.406, 0.771], [0.281, 0.757], [0.336, 0.583], [0.41, 0.389]]}, {'name': 'Passerelle', 'kind': 'comptage', 'seuil': 0.0, 'classes': [0], 'active': True, 'points': [[0.0, 0.653], [0.195, 0.611], [0.273, 0.736], [0.402, 0.778], [0.367, 0.868], [0.258, 1.0], [0.0, 1.0]]}, {'name': 'Voie du métrobus', 'kind': 'interdite', 'seuil': 0.0, 'classes': [0], 'active': True, 'points': [[0.551, 0.167], [0.609, 0.167], [0.629, 0.368], [0.68, 1.0], [0.398, 1.0], [0.5, 0.417]]}]}},
        "alertes": {_METROBUS: {
            "nom": "Station de métrobus",
            # véhicules bloqués et voyageurs qui attendent : pas une alerte par véhicule ou par personne
            "defauts": {"stationnement": {"active": True, "popup": True, "son": True, "gravite": 0, "seuil": 3600.0},
                        "maraudage": {"active": True, "popup": True, "son": True, "gravite": 0, "seuil": 900.0}},
            "regles": [
                {"id": "metro01", "nom": "Embouteillage sur les voies de gauche", "declencheur": "bouchon",
                 "classes": [1], "zone": "Voies de gauche", "seuil": 8.0, "delai_s": 30.0, "gravite": 3,
                 "popup": True, "son": True},
                {"id": "metro02", "nom": "Embouteillage sur les voies de droite", "declencheur": "bouchon",
                 "classes": [1], "zone": "Voies de droite", "seuil": 8.0, "delai_s": 30.0, "gravite": 2,
                 "popup": True, "son": True},
                {"id": "metro03", "nom": "Quai du métrobus bondé", "declencheur": "nombre", "classes": [0],
                 "zone": "Quai du métrobus", "seuil": 20.0, "delai_s": 30.0, "gravite": 2, "popup": True,
                 "son": False},
                {"id": "metro04", "nom": "Arrivée d'un métrobus", "declencheur": "ligne", "classes": [1],
                 "ligne": "Arrivée du métrobus", "sens": "deux", "gravite": 1, "popup": False, "son": False},
            ]}},
    },
]
