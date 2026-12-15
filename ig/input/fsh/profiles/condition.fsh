Profile: TogoCondition
Parent: Condition
Id: togo-condition
Title: "Profil Togo Condition (Diagnostic et Pathologie)"
Description: "Profil national pour l'enregistrement des diagnostics et problèmes de santé des patients au Togo, conforme aux 9 pathologies prioritaires nationales et au double codage CIM-10 / SNOMED CT."
* ^url = "http://interop-sante.gouv.tg/fhir/StructureDefinition/togo-condition"
* ^status = #active
* clinicalStatus 1..1 MS
* clinicalStatus from http://hl7.org/fhir/ValueSet/condition-clinical (required)
* verificationStatus MS
* verificationStatus from http://hl7.org/fhir/ValueSet/condition-ver-status (required)
* category 0..* MS
* category from http://hl7.org/fhir/ValueSet/condition-category (extensible)
* code 1..1 MS
* code from $TG_VS_PRIORITY (extensible)
* code.coding ^slicing.discriminator.type = #value
* code.coding ^slicing.discriminator.path = "system"
* code.coding ^slicing.rules = #open
* code.coding ^slicing.description = "Double codage international (CIM-10, SNOMED CT) et nomenclature locale togolaise"
* code.coding contains
    icd10 0..1 MS and
    snomed 0..1 MS and
    local 0..1 MS
* code.coding[icd10].system = $ICD10 (exactly)
* code.coding[icd10].code 1..1 MS
* code.coding[snomed].system = $SCT (exactly)
* code.coding[snomed].code 1..1 MS
* code.coding[local].system = $TG_CS_PRIORITY (exactly)
* code.coding[local].code 1..1 MS
* subject 1..1 MS
* subject only Reference(TogoPatient)
* encounter 0..1 MS
* encounter only Reference(TogoEncounter)
* onset[x] MS
* recordedDate MS
* note MS
