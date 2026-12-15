# Conteneur dédié pour la compilation FHIR Shorthand (FSH) via SUSHI (ADR D-07)
FROM node:20-alpine

RUN npm install -g fsh-sushi@3.21.0 \
    && npm cache clean --force \
    && mkdir -p /fhir-home/.fhir /workspace \
    && chmod 777 /fhir-home /fhir-home/.fhir \
    && chmod 755 /root

WORKDIR /workspace

ENTRYPOINT ["sushi"]
