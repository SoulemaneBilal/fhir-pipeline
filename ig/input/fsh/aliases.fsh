// =============================================================================
// Aliases for Togo FHIR Implementation Guide
// Canonical Authority: http://interop-sante.gouv.tg/fhir
// =============================================================================

// --- National Base Authority & SIDs ---
Alias: $BASE = http://interop-sante.gouv.tg/fhir
Alias: $PATIENT_MPI = http://interop-sante.gouv.tg/fhir/sid/patient-mpi
Alias: $PATIENT_NNI = http://interop-sante.gouv.tg/fhir/sid/nni
Alias: $PATIENT_LOCAL = http://interop-sante.gouv.tg/fhir/sid/patient-local
Alias: $FACILITY = http://interop-sante.gouv.tg/fhir/sid/facility
Alias: $DISTRICT = http://interop-sante.gouv.tg/fhir/sid/district
Alias: $REGION = http://interop-sante.gouv.tg/fhir/sid/region
Alias: $ENCOUNTER = http://interop-sante.gouv.tg/fhir/sid/encounter
Alias: $PRACTITIONER = http://interop-sante.gouv.tg/fhir/sid/practitioner

// --- National CodeSystems ---
Alias: $CS_FACILITY_CATEGORY = http://interop-sante.gouv.tg/fhir/cs/facility-category
Alias: $CS_HEALTH_REGION = http://interop-sante.gouv.tg/fhir/cs/health-region
Alias: $CS_HEALTH_DISTRICT = http://interop-sante.gouv.tg/fhir/cs/health-district
Alias: $CS_PRIORITY_PATHOLOGY = http://interop-sante.gouv.tg/fhir/cs/priority-pathology
Alias: $CS_PEV_VACCINES = http://interop-sante.gouv.tg/fhir/cs/pev-vaccines
Alias: $CS_LOCAL_TERMS = http://interop-sante.gouv.tg/fhir/cs/local-clinical-terms
Alias: $CS_AGE_PRECISION = http://interop-sante.gouv.tg/fhir/cs/age-precision
Alias: $CS_CONSENT_MODE = http://interop-sante.gouv.tg/fhir/cs/consent-mode

// Short aliases for CodeSystems
Alias: $TG_CS_PRIORITY = http://interop-sante.gouv.tg/fhir/cs/priority-pathology
Alias: $TG_CS_PEV = http://interop-sante.gouv.tg/fhir/cs/pev-vaccines

// --- National ValueSets (Short Canonical URIs) ---
Alias: $VS_FACILITY_CATEGORY = http://interop-sante.gouv.tg/fhir/vs/facility-category
Alias: $VS_HEALTH_REGION = http://interop-sante.gouv.tg/fhir/vs/health-region
Alias: $VS_HEALTH_DISTRICT = http://interop-sante.gouv.tg/fhir/vs/health-district
Alias: $VS_PRIORITY_PATHOLOGY = http://interop-sante.gouv.tg/fhir/vs/priority-pathology
Alias: $VS_PEV_VACCINES = http://interop-sante.gouv.tg/fhir/vs/pev-vaccines
Alias: $VS_AGE_PRECISION = http://interop-sante.gouv.tg/fhir/vs/age-precision
Alias: $VS_CONSENT_MODE = http://interop-sante.gouv.tg/fhir/vs/consent-mode

// --- French ValueSets Canonical URLs (Explicit Resource URLs) ---
Alias: $VS_TOGO_FACILITY_CATEGORIES_FR = http://interop-sante.gouv.tg/fhir/ValueSet/vs-togo-facility-categories-fr
Alias: $VS_TOGO_HEALTH_REGIONS_FR = http://interop-sante.gouv.tg/fhir/ValueSet/vs-togo-health-regions-fr
Alias: $VS_TOGO_HEALTH_DISTRICTS_FR = http://interop-sante.gouv.tg/fhir/ValueSet/vs-togo-health-districts-fr
Alias: $VS_TOGO_PRIORITY_CONDITIONS_FR = http://interop-sante.gouv.tg/fhir/ValueSet/vs-togo-priority-conditions-fr
Alias: $VS_TOGO_PEV_VACCINES_FR = http://interop-sante.gouv.tg/fhir/ValueSet/vs-togo-pev-vaccines-fr
Alias: $VS_TOGO_VITAL_SIGNS_LAB_FR = http://interop-sante.gouv.tg/fhir/ValueSet/vs-togo-vital-signs-lab-fr
Alias: $VS_TOGO_ESSENTIAL_MEDICATIONS_FR = http://interop-sante.gouv.tg/fhir/ValueSet/vs-togo-essential-medications-fr
Alias: $VS_TOGO_PROCEDURES_FR = http://interop-sante.gouv.tg/fhir/ValueSet/vs-togo-procedures-fr

// Short aliases for clinical profile bindings
Alias: $TG_VS_PRIORITY = http://interop-sante.gouv.tg/fhir/ValueSet/vs-togo-priority-conditions-fr
Alias: $TG_VS_OBS = http://interop-sante.gouv.tg/fhir/ValueSet/vs-togo-vital-signs-lab-fr
Alias: $TG_VS_PROC = http://interop-sante.gouv.tg/fhir/ValueSet/vs-togo-procedures-fr
Alias: $TG_VS_MED = http://interop-sante.gouv.tg/fhir/ValueSet/vs-togo-essential-medications-fr
Alias: $TG_VS_PEV = http://interop-sante.gouv.tg/fhir/ValueSet/vs-togo-pev-vaccines-fr

// --- National StructureDefinitions (Profiles & Extensions) ---
Alias: $PROFILE_PATIENT = http://interop-sante.gouv.tg/fhir/StructureDefinition/togo-patient
Alias: $PROFILE_ENCOUNTER = http://interop-sante.gouv.tg/fhir/StructureDefinition/togo-encounter
Alias: $PROFILE_CONDITION = http://interop-sante.gouv.tg/fhir/StructureDefinition/togo-condition
Alias: $PROFILE_OBSERVATION = http://interop-sante.gouv.tg/fhir/StructureDefinition/togo-observation
Alias: $PROFILE_PROCEDURE = http://interop-sante.gouv.tg/fhir/StructureDefinition/togo-procedure
Alias: $PROFILE_MEDICATION_REQUEST = http://interop-sante.gouv.tg/fhir/StructureDefinition/togo-medication-request
Alias: $PROFILE_IMMUNIZATION = http://interop-sante.gouv.tg/fhir/StructureDefinition/togo-immunization
Alias: $PROFILE_LOCATION = http://interop-sante.gouv.tg/fhir/StructureDefinition/togo-location
Alias: $PROFILE_ORGANIZATION = http://interop-sante.gouv.tg/fhir/StructureDefinition/togo-organization

Alias: $EXT_ESTIMATED_AGE = http://interop-sante.gouv.tg/fhir/StructureDefinition/estimated-age-precision
Alias: $EXT_LOCAL_FACILITY = http://interop-sante.gouv.tg/fhir/StructureDefinition/local-facility-identifier
Alias: $EXT_DISTRICT_REF = http://interop-sante.gouv.tg/fhir/StructureDefinition/health-district-reference
Alias: $EXT_CONSENT_MODE = http://interop-sante.gouv.tg/fhir/StructureDefinition/consent-mode

// --- International Reference Terminologies ---
Alias: $ICD10 = http://hl7.org/fhir/sid/icd-10
Alias: $SCT = http://snomed.info/sct
Alias: $SNOMED = http://snomed.info/sct
Alias: $LOINC = http://loinc.org
Alias: $ATC = http://www.whocc.no/atc
Alias: $UCUM = http://unitsofmeasure.org

// --- HL7 Standard Terminology Systems ---
Alias: $V3ActCode = http://terminology.hl7.org/CodeSystem/v3-ActCode
Alias: $ConditionClinical = http://terminology.hl7.org/CodeSystem/condition-clinical
Alias: $ConditionVerification = http://terminology.hl7.org/CodeSystem/condition-ver-status
Alias: $ObservationCategory = http://terminology.hl7.org/CodeSystem/observation-category
Alias: $MedicationRequestStatus = http://hl7.org/fhir/CodeSystem/medicationrequest-status
Alias: $MedicationRequestIntent = http://hl7.org/fhir/CodeSystem/medicationrequest-intent
Alias: $ImmunizationStatus = http://hl7.org/fhir/CodeSystem/immunization-status
