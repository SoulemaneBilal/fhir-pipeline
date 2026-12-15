-- ==============================================================================
-- DDL OHDSI OMOP CDM v5.4 pour PostgreSQL 15 (Base omop_cdm, ADR D-05)
-- Schémas : cdm54 (données cliniques) et vocab (vocabulaires Athena)
-- Compatible OHDSI Achilles et Data Quality Dashboard (DQD)
-- ==============================================================================

CREATE SCHEMA IF NOT EXISTS vocab;
CREATE SCHEMA IF NOT EXISTS cdm54;

-- ------------------------------------------------------------------------------
-- 1. Tables Vocabulaires OHDSI (schéma vocab)
-- ------------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS vocab.concept (
    concept_id          INTEGER       NOT NULL PRIMARY KEY,
    concept_name        VARCHAR(255)  NOT NULL,
    domain_id           VARCHAR(20)   NOT NULL,
    vocabulary_id       VARCHAR(20)   NOT NULL,
    concept_class_id    VARCHAR(20)   NOT NULL,
    standard_concept    VARCHAR(1)    NULL,
    concept_code        VARCHAR(50)   NOT NULL,
    valid_start_date    DATE          NOT NULL,
    valid_end_date      DATE          NOT NULL,
    invalid_reason      VARCHAR(1)    NULL
);

CREATE TABLE IF NOT EXISTS vocab.concept_relationship (
    concept_id_1        INTEGER       NOT NULL,
    concept_id_2        INTEGER       NOT NULL,
    relationship_id     VARCHAR(20)   NOT NULL,
    valid_start_date    DATE          NOT NULL,
    valid_end_date      DATE          NOT NULL,
    invalid_reason      VARCHAR(1)    NULL,
    PRIMARY KEY (concept_id_1, concept_id_2, relationship_id)
);

CREATE TABLE IF NOT EXISTS vocab.concept_synonym (
    concept_id            INTEGER       NOT NULL,
    concept_synonym_name  VARCHAR(1000) NOT NULL,
    language_concept_id   INTEGER       NOT NULL
);

CREATE TABLE IF NOT EXISTS vocab.vocabulary (
    vocabulary_id          VARCHAR(20)  NOT NULL PRIMARY KEY,
    vocabulary_name        VARCHAR(255) NOT NULL,
    vocabulary_reference   VARCHAR(255) NULL,
    vocabulary_version     VARCHAR(255) NULL,
    vocabulary_concept_id  INTEGER      NOT NULL
);

CREATE TABLE IF NOT EXISTS vocab.domain (
    domain_id          VARCHAR(20)  NOT NULL PRIMARY KEY,
    domain_name        VARCHAR(255) NOT NULL,
    domain_concept_id  INTEGER      NOT NULL
);

-- ------------------------------------------------------------------------------
-- 2. Tables Structures & Métadonnées CDM (schéma cdm54)
-- ------------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS cdm54.location (
    location_id            INTEGER      NOT NULL PRIMARY KEY,
    address_1              VARCHAR(50)  NULL,
    address_2              VARCHAR(50)  NULL,
    city                   VARCHAR(50)  NULL,
    state                  VARCHAR(20)  NULL,
    zip                    VARCHAR(9)   NULL,
    county                 VARCHAR(50)  NULL,
    location_source_value  VARCHAR(50)  NULL,
    country_concept_id     INTEGER      NULL,
    country_source_value   VARCHAR(80)  NULL,
    latitude               NUMERIC      NULL,
    longitude              NUMERIC      NULL
);

CREATE TABLE IF NOT EXISTS cdm54.care_site (
    care_site_id                  INTEGER      NOT NULL PRIMARY KEY,
    care_site_name                VARCHAR(255) NULL,
    place_of_service_concept_id   INTEGER      NULL,
    location_id                   INTEGER      NULL REFERENCES cdm54.location(location_id),
    care_site_source_value        VARCHAR(50)  NULL,
    place_of_service_source_value VARCHAR(50)  NULL
);

CREATE TABLE IF NOT EXISTS cdm54.cdm_source (
    cdm_source_name                 VARCHAR(255) NOT NULL,
    cdm_source_abbreviation         VARCHAR(25)  NOT NULL,
    cdm_holder                      VARCHAR(255) NOT NULL,
    source_description              TEXT         NULL,
    source_documentation_reference  VARCHAR(255) NULL,
    cdm_etl_reference               VARCHAR(255) NULL,
    source_release_date             DATE         NOT NULL,
    cdm_release_date                DATE         NOT NULL,
    cdm_version                     VARCHAR(10)  NOT NULL,
    cdm_version_concept_id          INTEGER      NOT NULL,
    vocabulary_version              VARCHAR(20)  NOT NULL
);

-- ------------------------------------------------------------------------------
-- 3. Tables Cliniques OMOP CDM 5.4 (schéma cdm54, 0 agrégat DHIS2 INV-04)
-- ------------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS cdm54.person (
    person_id                   INTEGER     NOT NULL PRIMARY KEY,
    gender_concept_id           INTEGER     NOT NULL,
    year_of_birth               INTEGER     NOT NULL,
    month_of_birth              INTEGER     NULL,
    day_of_birth                INTEGER     NULL,
    birth_datetime              TIMESTAMP   NULL,
    race_concept_id             INTEGER     NOT NULL,
    ethnicity_concept_id        INTEGER     NOT NULL,
    location_id                 INTEGER     NULL REFERENCES cdm54.location(location_id),
    provider_id                 INTEGER     NULL,
    care_site_id                INTEGER     NULL REFERENCES cdm54.care_site(care_site_id),
    person_source_value         VARCHAR(64) NULL,
    gender_source_value         VARCHAR(50) NULL,
    gender_source_concept_id    INTEGER     NULL,
    race_source_value           VARCHAR(50) NULL,
    race_source_concept_id      INTEGER     NULL,
    ethnicity_source_value      VARCHAR(50) NULL,
    ethnicity_source_concept_id INTEGER     NULL
);

CREATE TABLE IF NOT EXISTS cdm54.observation_period (
    observation_period_id         INTEGER NOT NULL PRIMARY KEY,
    person_id                     INTEGER NOT NULL REFERENCES cdm54.person(person_id),
    observation_period_start_date DATE    NOT NULL,
    observation_period_end_date   DATE    NOT NULL,
    period_type_concept_id        INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS cdm54.visit_occurrence (
    visit_occurrence_id           INTEGER     NOT NULL PRIMARY KEY,
    person_id                     INTEGER     NOT NULL REFERENCES cdm54.person(person_id),
    visit_concept_id              INTEGER     NOT NULL,
    visit_start_date              DATE        NOT NULL,
    visit_start_datetime          TIMESTAMP   NULL,
    visit_end_date                DATE        NOT NULL,
    visit_end_datetime            TIMESTAMP   NULL,
    visit_type_concept_id         INTEGER     NOT NULL,
    provider_id                   INTEGER     NULL,
    care_site_id                  INTEGER     NULL REFERENCES cdm54.care_site(care_site_id),
    visit_source_value            VARCHAR(64) NULL,
    visit_source_concept_id       INTEGER     NULL,
    admitted_from_concept_id      INTEGER     NULL,
    admitted_from_source_value    VARCHAR(50) NULL,
    discharged_to_concept_id      INTEGER     NULL,
    discharged_to_source_value    VARCHAR(50) NULL,
    preceding_visit_occurrence_id INTEGER     NULL
);

CREATE TABLE IF NOT EXISTS cdm54.condition_occurrence (
    condition_occurrence_id       INTEGER     NOT NULL PRIMARY KEY,
    person_id                     INTEGER     NOT NULL REFERENCES cdm54.person(person_id),
    condition_concept_id          INTEGER     NOT NULL,
    condition_start_date          DATE        NOT NULL,
    condition_start_datetime      TIMESTAMP   NULL,
    condition_end_date            DATE        NULL,
    condition_end_datetime        TIMESTAMP   NULL,
    condition_type_concept_id     INTEGER     NOT NULL,
    condition_status_concept_id   INTEGER     NULL,
    stop_reason                   VARCHAR(20) NULL,
    provider_id                   INTEGER     NULL,
    visit_occurrence_id           INTEGER     NULL REFERENCES cdm54.visit_occurrence(visit_occurrence_id),
    visit_detail_id               INTEGER     NULL,
    condition_source_value        VARCHAR(100) NULL,
    condition_source_concept_id   INTEGER     NULL,
    condition_status_source_value VARCHAR(50) NULL
);

CREATE TABLE IF NOT EXISTS cdm54.measurement (
    measurement_id                INTEGER     NOT NULL PRIMARY KEY,
    person_id                     INTEGER     NOT NULL REFERENCES cdm54.person(person_id),
    measurement_concept_id        INTEGER     NOT NULL,
    measurement_date              DATE        NOT NULL,
    measurement_datetime          TIMESTAMP   NULL,
    measurement_time              VARCHAR(10) NULL,
    measurement_type_concept_id   INTEGER     NOT NULL,
    operator_concept_id           INTEGER     NULL,
    value_as_number               NUMERIC     NULL,
    value_as_concept_id           INTEGER     NULL,
    unit_concept_id               INTEGER     NULL,
    range_low                     NUMERIC     NULL,
    range_high                    NUMERIC     NULL,
    provider_id                   INTEGER     NULL,
    visit_occurrence_id           INTEGER     NULL REFERENCES cdm54.visit_occurrence(visit_occurrence_id),
    visit_detail_id               INTEGER     NULL,
    measurement_source_value      VARCHAR(100) NULL,
    measurement_source_concept_id INTEGER     NULL,
    unit_source_value             VARCHAR(50) NULL,
    unit_source_concept_id        INTEGER     NULL,
    value_source_value            VARCHAR(100) NULL,
    measurement_event_id          INTEGER     NULL,
    meas_event_field_concept_id   INTEGER     NULL
);

CREATE TABLE IF NOT EXISTS cdm54.observation (
    observation_id                INTEGER     NOT NULL PRIMARY KEY,
    person_id                     INTEGER     NOT NULL REFERENCES cdm54.person(person_id),
    observation_concept_id        INTEGER     NOT NULL,
    observation_date              DATE        NOT NULL,
    observation_datetime          TIMESTAMP   NULL,
    observation_type_concept_id   INTEGER     NOT NULL,
    value_as_number               NUMERIC     NULL,
    value_as_string               VARCHAR(100) NULL,
    value_as_concept_id           INTEGER     NULL,
    qualifier_concept_id          INTEGER     NULL,
    unit_concept_id               INTEGER     NULL,
    provider_id                   INTEGER     NULL,
    visit_occurrence_id           INTEGER     NULL REFERENCES cdm54.visit_occurrence(visit_occurrence_id),
    visit_detail_id               INTEGER     NULL,
    observation_source_value      VARCHAR(100) NULL,
    observation_source_concept_id INTEGER     NULL,
    unit_source_value             VARCHAR(50) NULL,
    qualifier_source_value        VARCHAR(50) NULL,
    value_source_value            VARCHAR(100) NULL,
    observation_event_id          INTEGER     NULL,
    obs_event_field_concept_id    INTEGER     NULL
);

CREATE TABLE IF NOT EXISTS cdm54.drug_exposure (
    drug_exposure_id              INTEGER     NOT NULL PRIMARY KEY,
    person_id                     INTEGER     NOT NULL REFERENCES cdm54.person(person_id),
    drug_concept_id               INTEGER     NOT NULL,
    drug_exposure_start_date      DATE        NOT NULL,
    drug_exposure_start_datetime  TIMESTAMP   NULL,
    drug_exposure_end_date        DATE        NOT NULL,
    drug_exposure_end_datetime    TIMESTAMP   NULL,
    verbatim_end_date             DATE        NULL,
    drug_type_concept_id          INTEGER     NOT NULL,
    stop_reason                   VARCHAR(20) NULL,
    refills                       INTEGER     NULL,
    quantity                      NUMERIC     NULL,
    days_supply                   INTEGER     NULL,
    sig                           TEXT        NULL,
    route_concept_id              INTEGER     NULL,
    lot_number                    VARCHAR(50) NULL,
    provider_id                   INTEGER     NULL,
    visit_occurrence_id           INTEGER     NULL REFERENCES cdm54.visit_occurrence(visit_occurrence_id),
    visit_detail_id               INTEGER     NULL,
    drug_source_value             VARCHAR(100) NULL,
    drug_source_concept_id        INTEGER     NULL,
    route_source_value            VARCHAR(50) NULL,
    dose_unit_source_value        VARCHAR(50) NULL
);

CREATE TABLE IF NOT EXISTS cdm54.procedure_occurrence (
    procedure_occurrence_id       INTEGER     NOT NULL PRIMARY KEY,
    person_id                     INTEGER     NOT NULL REFERENCES cdm54.person(person_id),
    procedure_concept_id          INTEGER     NOT NULL,
    procedure_date                DATE        NOT NULL,
    procedure_datetime            TIMESTAMP   NULL,
    procedure_end_date            DATE        NULL,
    procedure_end_datetime        TIMESTAMP   NULL,
    procedure_type_concept_id     INTEGER     NOT NULL,
    modifier_concept_id           INTEGER     NULL,
    quantity                      INTEGER     NULL,
    provider_id                   INTEGER     NULL,
    visit_occurrence_id           INTEGER     NULL REFERENCES cdm54.visit_occurrence(visit_occurrence_id),
    visit_detail_id               INTEGER     NULL,
    procedure_source_value        VARCHAR(100) NULL,
    procedure_source_concept_id   INTEGER     NULL,
    modifier_source_value         VARCHAR(50) NULL
);
