# Serveur de fichiers Sentinel Vision : nginx qui sert le dossier donnees/ en lecture seule
# (application, paquet de modèles, vidéos de démo, index.json). Aucune autre fonction.
FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
RUN mkdir -p /srv/sentinel
VOLUME ["/srv/sentinel"]
EXPOSE 80
HEALTHCHECK --interval=30s --timeout=3s CMD wget -qO- http://127.0.0.1/sante || exit 1
