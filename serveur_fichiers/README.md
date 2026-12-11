# Serveur de fichiers Sentinel Vision

Un conteneur nginx qui ne fait qu'une chose : mettre à disposition, en lecture seule, les fichiers que le logiciel
télécharge à la demande. Adresse attendue par le logiciel : `https://sentinnel.corextension.fr`
(modifiable dans Paramètres → Données, ou avec la variable `SENTINEL_SERVEUR`).

## Contenu servi (`donnees/`, préparé par `publier.py`)

```
index.json                              versions, tailles, sha256 (lu par le lanceur et le logiciel)
application/SentinelVision_<v>.zip      l'application (dossier dist/SentinelVision zippé)
paquets/sentinel_demo_pack_<date>.zip   paquet de modèles SANS les vidéos de démo
demos/...                               vidéos de démo, téléchargées seulement quand on lance la démo
```

## Publier une nouvelle version (sur le PC de développement)

```powershell
powershell -ExecutionPolicy Bypass -File .\sentinel_demo\construire_exe.ps1 -Publier
```

Le script construit l'application et le lanceur, puis prépare `serveur_fichiers\donnees`. Pour republier seulement un
nouveau paquet : `python serveur_fichiers\publier.py --paquet chemin\sentinel_demo_pack_….zip`.

## Déployer (sur le serveur)

1. Copier `serveur_fichiers/` (avec `donnees/`) sur le serveur, par exemple avec `scp -r` ou `rsync`.
2. `docker compose up -d --build`. Le conteneur écoute sur le port 8080.
3. Faire pointer `sentinnel.corextension.fr` (DNS) vers le serveur, et le proxy HTTPS existant vers `127.0.0.1:8080`.
   Exemple Caddy : `sentinnel.corextension.fr { reverse_proxy 127.0.0.1:8080 }`.
4. Vérifier : `https://sentinnel.corextension.fr/sante` répond `ok` et `/index.json` s'affiche.

Republier ensuite = remplacer le contenu de `donnees/` (le dossier est monté), sans reconstruire l'image.
