#!/usr/bin/env Rscript
# Exécution officielle OHDSI Achilles et DataQualityDashboard contre PostgreSQL omop_cdm (Étape 16)
# Usage conteneurisé :
#   docker build -t fhir-ohdsi-dqd docker/ohdsi
#   docker run --rm --network fhir-pipeline_net \
#     -e POSTGRES_HOST=postgres -e POSTGRES_USER=pipeline_admin \
#     -e POSTGRES_PASSWORD="$POSTGRES_PASSWORD" -e OMOP_DB=omop_cdm \
#     -v $(pwd)/docs/reports/omop_dqd:/output fhir-ohdsi-dqd

suppressPackageStartupMessages({
  library(DatabaseConnector)
  library(Achilles)
  library(DataQualityDashboard)
  library(jsonlite)
})

pg_host <- Sys.getenv("POSTGRES_HOST", "localhost")
pg_port <- as.integer(Sys.getenv("POSTGRES_PORT", "5432"))
pg_db <- Sys.getenv("OMOP_DB", "omop_cdm")
pg_user <- Sys.getenv("POSTGRES_USER", "pipeline_admin")
pg_password <- Sys.getenv("POSTGRES_PASSWORD", "")
if (!nzchar(pg_password)) {
  stop("Variable d'environnement POSTGRES_PASSWORD obligatoire (aucun mot de passe par défaut).")
}
cdm_schema <- Sys.getenv("CDM_SCHEMA", "cdm54")
vocab_schema <- Sys.getenv("VOCAB_SCHEMA", "vocab")
results_schema <- Sys.getenv("RESULTS_SCHEMA", "results")
output_dir <- Sys.getenv("OUTPUT_DIR", "/output")
cdm_source_name <- Sys.getenv("CDM_SOURCE_NAME", "Togo Synthetic FHIR-to-OMOP Pipeline")
jdbc_folder <- Sys.getenv("DATABASECONNECTOR_JAR_FOLDER", "/opt/ohdsi/jdbc")

dir.create(output_dir, recursive = TRUE, showWarnings = FALSE)

connection_details <- DatabaseConnector::createConnectionDetails(
  dbms = "postgresql",
  server = paste0(pg_host, "/", pg_db),
  port = pg_port,
  user = pg_user,
  password = pg_password,
  pathToDriver = jdbc_folder
)

message("[OHDSI] Création du schéma results si absent...")
conn <- DatabaseConnector::connect(connection_details)
DatabaseConnector::executeSql(
  conn,
  sprintf("CREATE SCHEMA IF NOT EXISTS %s;", results_schema)
)
DatabaseConnector::disconnect(conn)

message("[OHDSI] Exécution d'Achilles sur OMOP CDM 5.4...")
achilles_result <- Achilles::achilles(
  connectionDetails = connection_details,
  cdmDatabaseSchema = cdm_schema,
  resultsDatabaseSchema = results_schema,
  vocabDatabaseSchema = vocab_schema,
  sourceName = cdm_source_name,
  cdmVersion = "5.4",
  createTable = TRUE,
  smallCellCount = 0,
  numThreads = 1,
  outputFolder = file.path(output_dir, "achilles_logs")
)

message("[OHDSI] Exécution du Data Quality Dashboard (DQD)...")
dqd_result <- DataQualityDashboard::executeDqChecks(
  connectionDetails = connection_details,
  cdmDatabaseSchema = cdm_schema,
  resultsDatabaseSchema = results_schema,
  vocabDatabaseSchema = vocab_schema,
  cdmSourceName = cdm_source_name,
  cdmVersion = "5.4",
  numThreads = 1,
  sqlOnly = FALSE,
  outputFolder = output_dir,
  outputFile = "dqd_results_ohdsi_r.json",
  verboseMode = TRUE,
  writeToTable = TRUE,
  writeToCsv = FALSE
)

summary_payload <- list(
  engineUsed = "ohdsi_r",
  cdmSourceName = cdm_source_name,
  cdmVersion = "5.4",
  cdmSchema = cdm_schema,
  vocabSchema = vocab_schema,
  resultsSchema = results_schema,
  completedAt = format(Sys.time(), "%Y-%m-%dT%H:%M:%SZ", tz = "UTC")
)
jsonlite::write_json(
  summary_payload,
  path = file.path(output_dir, "ohdsi_r_execution_meta.json"),
  auto_unbox = TRUE,
  pretty = TRUE
)

message("[OHDSI] Exécution Achilles + DQD terminée avec succès dans : ", output_dir)
