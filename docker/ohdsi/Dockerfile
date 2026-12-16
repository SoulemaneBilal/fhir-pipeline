# Image Docker dédiée OHDSI Achilles & DataQualityDashboard (Étape 16)
# Permet d'exécuter les packages R officiels OHDSI contre la base PostgreSQL omop_cdm (ADR D-05).
FROM rocker/r-ver:4.3.3

LABEL maintainer="fhir-pipeline" \
      description="OHDSI Achilles et DataQualityDashboard pour OMOP CDM 5.4 (PostgreSQL)"

RUN apt-get update && apt-get install -y --no-install-recommends \
        default-jdk \
        libcurl4-openssl-dev \
        libssl-dev \
        libxml2-dev \
        libpq-dev \
        git \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/*

ENV DATABASECONNECTOR_JAR_FOLDER=/opt/ohdsi/jdbc

RUN mkdir -p /opt/ohdsi/jdbc /opt/ohdsi/scripts /output

RUN Rscript -e " \
    install.packages(c('remotes', 'jsonlite', 'rJava'), repos = 'https://cloud.r-project.org'); \
    remotes::install_github('OHDSI/SqlRender', upgrade = 'never'); \
    remotes::install_github('OHDSI/DatabaseConnector', upgrade = 'never'); \
    remotes::install_github('OHDSI/Achilles', upgrade = 'never'); \
    remotes::install_github('OHDSI/DataQualityDashboard', upgrade = 'never'); \
    DatabaseConnector::downloadJdbcDrivers('postgresql', pathToDriver = '/opt/ohdsi/jdbc') \
"

COPY run_achilles_dqd.R /opt/ohdsi/scripts/run_achilles_dqd.R

WORKDIR /opt/ohdsi/scripts

ENTRYPOINT ["Rscript", "/opt/ohdsi/scripts/run_achilles_dqd.R"]
